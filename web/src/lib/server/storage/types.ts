import { StorageError } from '../errors.ts';

export interface Range {
    start: number;
    length: number;
}

/** `short` work is for the server itself and read at once; a `stream` goes to a visitor. */
export type Purpose = 'stream' | 'short';

/** Reads files of the backup. Paths are relative and use `/`. There is nothing to write with. */
export interface Storage {
    /** Shown on the About page. Never contains credentials. */
    readonly label: string;
    /** Size in bytes, or null if there is no such file. */
    stat(path: string, signal?: AbortSignal): Promise<number | null>;
    /**
     * Streams a part of a file. Rejects if there is not even a first byte, so that the caller
     * can still answer with an error. Cancelling the stream or aborting frees all resources.
     */
    read(
        path: string,
        range: Range,
        signal?: AbortSignal,
        purpose?: Purpose,
    ): Promise<ReadableStream<Uint8Array>>;
}

/** Paths come from the catalog; still, never leave the backup folder. */
export function checkPath(path: string): string {
    const parts = path.split('/');
    if (
        path.includes('\0') ||
        path.includes('\\') ||
        parts.some((p) => !p || p === '.' || p === '..')
    )
        throw new StorageError('unsafe path in the catalog');
    return path;
}
