import { realpath, stat } from 'node:fs/promises';
import { join, resolve, sep } from 'node:path';
import { StorageError } from '../errors.ts';
import { checkPath, type Range, type Storage } from './types.ts';

export class LocalStorage implements Storage {
    readonly label = 'local folder';
    readonly #root: string;

    constructor(root: string) {
        this.#root = resolve(root);
    }

    async #resolve(path: string): Promise<string | null> {
        const full = join(this.#root, checkPath(path));
        try {
            const [root, real] = await Promise.all([realpath(this.#root), realpath(full)]);
            if (!real.startsWith(root.endsWith(sep) ? root : root + sep))
                throw new StorageError('a link in the backup leads out of its folder');
            return real;
        } catch (error) {
            const code = (error as NodeJS.ErrnoException).code;
            if (code === 'ENOENT' || code === 'ENOTDIR') return null;
            if (error instanceof StorageError) throw error;
            throw new StorageError(`cannot read a file: ${code}`, { cause: error });
        }
    }

    async stat(path: string): Promise<number | null> {
        const file = await this.#resolve(path);
        if (!file) return null;
        const info = await stat(file);
        return info.isFile() ? info.size : null;
    }

    async read(path: string, { start, length }: Range): Promise<ReadableStream<Uint8Array>> {
        const file = await this.#resolve(path);
        if (!file) throw new StorageError('the file is missing in the backup folder');
        return Bun.file(file)
            .slice(start, start + length)
            .stream();
    }
}
