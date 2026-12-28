/** The parts of `node:path`, `node:url`, `node:os`, `node:crypto` and `node:net` that the server uses. */

export const sep = '/';

/** All paths of the demo are absolute, and none has `..`. */
export const join = (...parts: string[]): string =>
    `/${parts
        .join('/')
        .split('/')
        .filter((part) => part && part !== '.')
        .join('/')}`;
export const resolve = join;

export const isAbsolute = (path: string): boolean => path.startsWith('/');
export const dirname = (path: string): string => path.slice(0, path.lastIndexOf('/')) || '/';

export const homedir = (): string => '/';
export const tmpdir = (): string => '/tmp';
export const pathToFileURL = (path: string): URL => new URL(`file://${path}`);
export const randomUUID = (): string => crypto.randomUUID();

/** Asked only for host names, which the demo does not pass on. */
export const isIP = (): number => 0;
