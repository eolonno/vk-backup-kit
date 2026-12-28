import { files } from './state.ts';

/** The part of `node:fs` and `node:fs/promises` that the server uses. Nothing can be written. */

interface Info {
    ino: number;
    size: number;
    mtimeMs: number;
    isFile: () => boolean;
}

/** The end of the period that the data covers, as the About page shows it. */
const CHANGED = Date.UTC(2026, 10, 30, 18, 0);

function missing(path: string): Error {
    return Object.assign(new Error(`no file at ${path}`), { code: 'ENOENT' });
}

function info(path: string): Info | undefined {
    const size = files.sizes.get(path);
    if (size === undefined) return undefined;
    return { ino: 1, size, mtimeMs: CHANGED, isFile: () => true };
}

export const existsSync = (path: string): boolean => files.sizes.has(path);

export function statSync(path: string, options?: { throwIfNoEntry?: boolean }): Info | undefined {
    const found = info(path);
    if (!found && options?.throwIfNoEntry !== false) throw missing(path);
    return found;
}

export function readFileSync(path: string): never {
    throw missing(path);
}

export const stat = async (path: string) => statSync(path);

export async function realpath(path: string): Promise<string> {
    const folder = `${path}/`;
    if (!files.sizes.has(path) && ![...files.sizes.keys()].some((file) => file.startsWith(folder)))
        throw missing(path);
    return path;
}

export async function readdir(path: string): Promise<string[]> {
    const folder = `${path}/`;
    return [...files.sizes.keys()]
        .filter((file) => file.startsWith(folder))
        .map((file) => file.slice(folder.length));
}

const nothing = async (): Promise<void> => {};
export { nothing as mkdir, nothing as rename, nothing as rm, nothing as utimes };
