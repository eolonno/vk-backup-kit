import { randomUUID } from 'node:crypto';
import { mkdir, readdir, rename, rm, stat, utimes } from 'node:fs/promises';
import { join } from 'node:path';
import { Database } from 'bun:sqlite';
import type { Dimensions } from '../db/rows.ts';
import { log } from '../log/index.ts';

const KEY = /^[0-9a-f]{64}-\d{2,4}$/;
const NAME = /^([0-9a-f]{64}-\d{2,4})\.webp$/;

/**
 * Thumbnails on the local disk, named after the hash of the file and the size of the thumbnail.
 * The least recently used go when the limit is reached. The folder can be deleted at any time.
 */
export class ThumbCache {
    readonly #entries = new Map<string, number>(); // key -> bytes, least recently used first
    readonly #dimensions = new Map<string, Dimensions>();
    #db: Database | null = null;
    #bytes = 0;

    private constructor(
        readonly root: string,
        /** A change counts from the next new thumbnail on. */
        public maxBytes: number,
    ) {}

    static async open(root: string, maxBytes: number): Promise<ThumbCache> {
        const cache = new ThumbCache(join(root, 'thumbs'), maxBytes);
        await mkdir(cache.root, { recursive: true, mode: 0o700 });
        const found: { key: string; size: number; used: number }[] = [];
        for (const name of await readdir(cache.root, { recursive: true })) {
            const path = join(cache.root, name);
            const key = NAME.exec(name.split('/').at(-1)!)?.[1];
            if (key) {
                const info = await stat(path).catch(() => null);
                if (info) found.push({ key, size: info.size, used: info.mtimeMs });
            } else if (name.endsWith('.part')) await rm(path, { force: true });
        }
        found.sort((a, b) => a.used - b.used);
        for (const { key, size } of found) {
            cache.#entries.set(key, size);
            cache.#bytes += size;
        }
        cache.#openDimensions(join(root, 'dimensions.sqlite'));
        return cache;
    }

    #openDimensions(path: string): void {
        try {
            this.#db = new Database(path, { create: true });
            this.#db.run('PRAGMA journal_mode = WAL');
            this.#db.run('PRAGMA synchronous = OFF');
            this.#db.run(
                `CREATE TABLE IF NOT EXISTS dimensions(
                    sha256 TEXT PRIMARY KEY, width INTEGER NOT NULL, height INTEGER NOT NULL
                ) WITHOUT ROWID`,
            );
            for (const row of this.#db
                .query<Dimensions & { sha256: string }, []>('SELECT * FROM dimensions')
                .iterate())
                this.#dimensions.set(row.sha256, { width: row.width, height: row.height });
        } catch (error) {
            log.warn('cannot keep picture sizes between starts', { error });
            this.#db = null;
        }
    }

    get usage(): { files: number; bytes: number; maxBytes: number } {
        return { files: this.#entries.size, bytes: this.#bytes, maxBytes: this.maxBytes };
    }

    dimensions(sha256: string): Dimensions | null {
        return this.#dimensions.get(sha256) ?? null;
    }

    setDimensions(sha256: string, { width, height }: Dimensions): void {
        if (this.#dimensions.has(sha256)) return;
        this.#dimensions.set(sha256, { width, height });
        this.#db
            ?.query('INSERT OR REPLACE INTO dimensions VALUES(?, ?, ?)')
            .run(sha256, width, height);
    }

    #path(key: string): string {
        if (!KEY.test(key)) throw new Error('not a thumbnail key');
        return join(this.root, key.slice(0, 2), `${key}.webp`);
    }

    async get(key: string): Promise<Uint8Array<ArrayBuffer> | null> {
        const path = this.#path(key);
        const size = this.#entries.get(key);
        if (size === undefined) return null;
        try {
            const data = await Bun.file(path).bytes();
            this.#entries.delete(key); // to the end of the line
            this.#entries.set(key, size);
            const now = new Date();
            void utimes(path, now, now).catch(() => {});
            return data;
        } catch {
            this.#forget(key);
            return null;
        }
    }

    async put(key: string, data: Uint8Array): Promise<void> {
        const path = this.#path(key);
        const part = `${path}.${randomUUID()}.part`;
        try {
            await mkdir(join(this.root, key.slice(0, 2)), { recursive: true, mode: 0o700 });
            await Bun.write(part, data);
            await rename(part, path);
        } catch (error) {
            await rm(part, { force: true }).catch(() => {});
            log.warn('cannot write to the thumbnail cache', { error });
            return;
        }
        this.#forget(key);
        this.#entries.set(key, data.byteLength);
        this.#bytes += data.byteLength;
        if (this.#bytes > this.maxBytes) await this.#evict();
    }

    #forget(key: string): void {
        this.#bytes -= this.#entries.get(key) ?? 0;
        this.#entries.delete(key);
    }

    /** Down to 90 %, so that not every new thumbnail has to clean up. */
    async #evict(): Promise<void> {
        const gone: string[] = [];
        for (const key of this.#entries.keys()) {
            if (this.#bytes <= this.maxBytes * 0.9) break;
            this.#forget(key);
            gone.push(key);
        }
        await Promise.all(gone.map((key) => rm(this.#path(key), { force: true })));
    }
}
