/** What the replacements of the Bun and Node modules share. Filled before the server starts. */
export interface Files {
    /** Size of every file, by its path as the server sees it. */
    sizes: Map<string, number>;
    /** Files that are read as databases. */
    databases: Map<string, Uint8Array>;
    /** Loads any other file. */
    load: (path: string) => Promise<Response>;
}

export const files: Files = {
    sizes: new Map(),
    databases: new Map(),
    load: () => Promise.reject(new Error('not started')),
};

/** The folder of the server, which exists only in `files`. */
export const ROOT = '/demo';
export const CATALOG = `${ROOT}/catalog.sqlite`;
export const DIMENSIONS = `${ROOT}/cache/dimensions.sqlite`;
