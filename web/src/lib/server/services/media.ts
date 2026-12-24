import type { Config } from '../config/index.ts';
import { NotFound, StorageError } from '../errors.ts';
import type { MediaRepository, StoredFile } from '../repositories/media.ts';
import { Limit } from '../storage/limit.ts';
import type { Range, Storage } from '../storage/index.ts';
import type { ThumbCache } from '../thumbs/cache.ts';
import { renderThumbnail } from '../thumbs/render.ts';

export const THUMB_SIZES = [320, 640, 1280] as const;
export type ThumbSize = (typeof THUMB_SIZES)[number];

const MAX_SOURCE_BYTES = 100 * 2 ** 20;
const MAX_KNOWN_SIZES = 10_000;

/** One readable copy of a file. */
export interface Source {
    path: string;
    size: number;
    etag: string;
}

export class MediaService {
    readonly #sizes = new Map<string, number | null>();
    /** Each one holds a file in memory. */
    readonly #rendering = new Limit(4);
    readonly #inFlight = new Map<string, Promise<Uint8Array<ArrayBuffer>>>();

    constructor(
        private readonly files: MediaRepository,
        private readonly storage: Storage,
        readonly thumbs: ThumbCache,
        private readonly config: Pick<Config, 'preferEnriched'>,
    ) {}

    /** The enriched copy has the embedded date, so it is the better download. */
    async source(sha256: string): Promise<{ file: StoredFile; source: Source }> {
        const file = this.files.file(sha256);
        if (file.enriched && (this.config.preferEnriched || !file.original)) {
            const size = await this.#enrichedSize(file.enriched);
            if (size !== null) {
                const etag = file.enriched.sha256 ?? `${sha256}-enriched`;
                return { file, source: { path: file.enriched.path, size, etag } };
            }
        }
        if (!file.original) throw new StorageError('the file is not in the storage');
        return { file, source: { path: file.original, size: file.size, etag: sha256 } };
    }

    /**
     * The catalog only knows the size of originals. Asking rclone is slow: remember it, until
     * `metadata` writes the copy again.
     */
    async #enrichedSize(copy: { path: string; sha256: string | null }): Promise<number | null> {
        const { path } = copy;
        const key = `${copy.sha256}:${path}`;
        const known = this.#sizes.get(key);
        if (known !== undefined) return known;
        try {
            const size = await this.storage.stat(path);
            if (this.#sizes.size >= MAX_KNOWN_SIZES) this.#sizes.clear();
            this.#sizes.set(key, size);
            return size;
        } catch {
            return null; // the original is still there
        }
    }

    open(source: Source, range: Range, signal?: AbortSignal): Promise<ReadableStream<Uint8Array>> {
        return this.storage.read(source.path, range, signal);
    }

    async thumbnail(sha256: string, size: ThumbSize): Promise<Uint8Array<ArrayBuffer>> {
        const key = `${sha256}-${size}`;
        const cached = await this.thumbs.get(key);
        if (cached) return cached;
        // Not tied to one request: several may wait for the same picture, and it is kept.
        let work = this.#inFlight.get(key);
        if (!work) {
            work = this.#render(sha256, size, key).finally(() => this.#inFlight.delete(key));
            this.#inFlight.set(key, work);
        }
        return work;
    }

    async #render(sha256: string, size: ThumbSize, key: string): Promise<Uint8Array<ArrayBuffer>> {
        const file = this.files.file(sha256);
        const path = file.original ?? file.enriched?.path;
        if (!path) throw new StorageError('the file is not in the storage');
        if (file.size > MAX_SOURCE_BYTES) throw new NotFound('no thumbnail: too large');
        return this.#rendering.run(async () => {
            const length = file.original ? file.size : await this.storage.stat(path);
            if (!length) throw new StorageError('the file is missing in the storage');
            const stream = await this.storage.read(path, { start: 0, length }, undefined, 'short');
            const thumb = await renderThumbnail(await new Response(stream).bytes(), size);
            this.thumbs.setDimensions(sha256, thumb.original);
            await this.thumbs.put(key, thumb.data);
            return thumb.data;
        });
    }
}
