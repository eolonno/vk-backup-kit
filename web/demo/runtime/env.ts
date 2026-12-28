import { workerFetch } from './worker.ts';
import { CATALOG, files, ROOT } from './state.ts';

/** The globals of Bun that the server uses. This module has to be imported first. */

const TYPES: Record<string, string> = {
    jpg: 'image/jpeg',
    png: 'image/png',
    webp: 'image/webp',
    mp3: 'audio/mpeg',
    ogg: 'audio/ogg',
    mp4: 'video/mp4',
    pdf: 'application/pdf',
    txt: 'text/plain',
};

const outer = globalThis as unknown as Record<string, unknown>;

outer.process = {
    env: {
        VKBACKUP_CATALOG: CATALOG,
        VKBACKUP_LOCAL_ROOT: `${ROOT}/backup`,
        VKBACKUP_CACHE_DIR: `${ROOT}/cache`,
        VKBACKUP_WORKER_SOCKET: `${ROOT}/worker.sock`,
        LOG_LEVEL: 'warn',
    },
    // SvelteKit then handles one request after the other, because it cannot tell them apart
    // without AsyncLocalStorage. Otherwise `link()` would not know the page that is rendered.
    versions: { webcontainer: 'demo' },
    stdout: { write: (line: string) => console.log(line.trimEnd()) },
    stderr: { write: (line: string) => console.warn(line.trimEnd()) },
    exit() {
        throw new Error('the server cannot start');
    },
};

outer.setImmediate = (run: (...args: unknown[]) => void, ...args: unknown[]) =>
    setTimeout(run, 0, ...args);

outer.Bun = {
    file: (path: string) => ({
        type: TYPES[path.split('.').at(-1)!] ?? 'application/octet-stream',
        bytes: async () => new Uint8Array(await (await files.load(path)).arrayBuffer()),
        slice: (start: number, end: number) => ({
            stream() {
                const { readable, writable } = new TransformStream<Uint8Array, Uint8Array>();
                files
                    .load(path)
                    .then((response) => response.blob())
                    .then((blob) => blob.slice(start, end).stream().pipeTo(writable))
                    .catch((error) => writable.abort(error).catch(() => {}));
                return readable;
            },
        }),
    }),
    write: () => Promise.resolve(0),
};

const realFetch = globalThis.fetch.bind(globalThis);
globalThis.fetch = ((input: RequestInfo | URL, init?: RequestInit) =>
    typeof input === 'string' && input.startsWith('http://worker/')
        ? workerFetch(new URL(input).pathname, init)
        : realFetch(input, init)) as typeof fetch;

// Missing in Safari
const streams = ReadableStream.prototype as unknown as Record<symbol, unknown>;
streams[Symbol.asyncIterator] ??= async function* (this: ReadableStream) {
    const reader = this.getReader();
    try {
        for (;;) {
            const { done, value } = await reader.read();
            if (done) return;
            yield value;
        }
    } finally {
        reader.releaseLock();
    }
};
