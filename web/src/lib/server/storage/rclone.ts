import type { Subprocess } from 'bun';
import { StorageError } from '../errors.ts';
import { redact } from '../log/index.ts';
import { Limit } from './limit.ts';
import { checkPath, type Range, type Storage } from './types.ts';

const NOT_FOUND = new Set([3, 4]); // rclone exit codes: directory / file not found

export interface RcloneOptions {
    remote: string;
    binary?: string;
    /** rclone processes at a time. Each needs some 50 MB of memory. */
    concurrency?: number;
    /** For the first byte and for `stat`. */
    timeoutMs?: number;
    /** A paused player stops reading; it asks for the rest again later. */
    idleMs?: number;
}

type Reader = Subprocess<'ignore', 'pipe', 'pipe'>;

/**
 * Any rclone remote. The remote is set up by rclone's own means: a config file, or
 * `RCLONE_CONFIG_*` variables, which the process inherits.
 */
export class RcloneStorage implements Storage {
    readonly label: string;
    readonly #remote: string;
    readonly #binary: string;
    readonly #limit: Limit;
    readonly #timeoutMs: number;
    readonly #idleMs: number;

    constructor(options: RcloneOptions) {
        const { remote } = options;
        this.#remote = /[:/]$/.test(remote) ? remote : `${remote}/`;
        // An on-the-fly remote (":webdav,url=...,pass=...:") can hold credentials.
        this.label = remote.startsWith(':') ? 'rclone' : `rclone (${remote.split(':')[0]})`;
        this.#binary = options.binary ?? 'rclone';
        this.#limit = new Limit(options.concurrency ?? 6);
        this.#timeoutMs = options.timeoutMs ?? 30_000;
        this.#idleMs = options.idleMs ?? 60_000;
    }

    #spawn(...args: string[]): Reader {
        try {
            return Bun.spawn([this.#binary, ...args], {
                stdin: 'ignore',
                stdout: 'pipe',
                stderr: 'pipe',
            });
        } catch (error) {
            throw new StorageError(`cannot start ${this.#binary}; is rclone installed?`, {
                cause: error,
            });
        }
    }

    async #failure(action: string, process: Reader): Promise<StorageError> {
        const lines = (await new Response(process.stderr).text()).trim().split('\n');
        const reason = redact(lines.at(-1) ?? '').slice(-300) || 'no error output';
        return new StorageError(`rclone ${action} failed (exit ${process.exitCode}): ${reason}`);
    }

    async stat(path: string, signal?: AbortSignal): Promise<number | null> {
        const target = this.#remote + checkPath(path);
        return this.#limit.run(async () => {
            const process = this.#spawn(
                'lsjson',
                '--stat',
                '--no-modtime',
                '--no-mimetype',
                target,
            );
            const watch = this.#watch(process, signal);
            try {
                const [output, code] = await Promise.all([
                    new Response(process.stdout).text(),
                    process.exited,
                ]);
                watch.check();
                if (NOT_FOUND.has(code)) return null;
                if (code !== 0) throw await this.#failure('lsjson', process);
                const info = JSON.parse(output || 'null') as {
                    Size: number;
                    IsDir: boolean;
                } | null;
                return info && !info.IsDir ? info.Size : null;
            } finally {
                watch.stop();
            }
        }, signal);
    }

    async read(
        path: string,
        { start, length }: Range,
        signal?: AbortSignal,
    ): Promise<ReadableStream<Uint8Array>> {
        const target = this.#remote + checkPath(path);
        const release = await this.#limit.acquire(signal);
        let process: Reader;
        try {
            process = this.#spawn('cat', '--offset', `${start}`, '--count', `${length}`, target);
        } catch (error) {
            release();
            throw error;
        }
        const watch = this.#watch(process, signal);
        void process.exited.then(release, release);
        const source = process.stdout.getReader();
        let pending: Uint8Array | null = null;
        try {
            const first = await source.read();
            if (first.done && length > 0) {
                await process.exited;
                watch.check();
                throw process.exitCode === 0
                    ? new StorageError('rclone sent no data')
                    : await this.#failure('cat', process);
            }
            pending = first.value ?? null;
        } catch (error) {
            watch.stop();
            process.kill('SIGKILL');
            throw error;
        }

        let sent = 0;
        const idleMs = this.#idleMs;
        const failure = () => this.#failure('cat', process);
        const end = () => {
            watch.stop();
            process.kill('SIGKILL');
        };
        return new ReadableStream<Uint8Array>(
            {
                async pull(controller) {
                    watch.restart(idleMs);
                    try {
                        const chunk = pending ?? (await source.read()).value;
                        pending = null;
                        if (chunk) {
                            sent += chunk.byteLength;
                            controller.enqueue(chunk);
                            // While the client does not read, this function is not called.
                            watch.restart(idleMs);
                            return;
                        }
                        await process.exited;
                        watch.check();
                        watch.stop();
                        if (process.exitCode !== 0) throw await failure();
                        if (sent !== length) throw new StorageError('the stored file is too short');
                        controller.close();
                    } catch (error) {
                        end();
                        controller.error(error);
                    }
                },
                cancel: end,
            },
            { highWaterMark: 0 },
        );
    }

    /** Kills the process when the client has left or nothing happens for too long. */
    #watch(process: Reader, signal?: AbortSignal) {
        let late = false;
        let timer: Timer;
        const kill = () => process.kill('SIGKILL');
        const start = (ms: number) => {
            timer = setTimeout(() => {
                late = true;
                kill();
            }, ms);
        };
        start(this.#timeoutMs);
        signal?.addEventListener('abort', kill, { once: true });
        return {
            restart(ms: number) {
                clearTimeout(timer);
                start(ms);
            },
            stop() {
                clearTimeout(timer);
                signal?.removeEventListener('abort', kill);
            },
            check() {
                signal?.throwIfAborted();
                if (late) throw new StorageError('rclone did not answer in time');
            },
        };
    }
}
