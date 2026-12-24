import { Database, constants } from 'bun:sqlite';
import { existsSync, statSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { CatalogError } from '../errors.ts';

/** The schema of `src/vkbackup/catalog.py` that the queries here are written for. */
export const SCHEMA_VERSION = 2;

/**
 * Opens a catalog without ever creating, upgrading or changing it.
 *
 * Reading a WAL database needs its -shm file, which SQLite cannot create on a read-only mount.
 * If there is no WAL to read, the file is opened as immutable instead.
 */
export function openCatalog(path: string): Database {
    if (!existsSync(path))
        throw new CatalogError(`no catalog at ${path}; run \`vkbackup index\` first`);
    const uri = `${pathToFileURL(resolve(path)).href}?mode=ro`;
    const wal = `${path}-wal`;
    const attempts = [uri];
    if (!existsSync(wal) || statSync(wal).size === 0) attempts.push(`${uri}&immutable=1`);
    let cause: unknown;
    for (const attempt of attempts) {
        let db: Database | undefined;
        try {
            db = new Database(attempt, constants.SQLITE_OPEN_READONLY | constants.SQLITE_OPEN_URI);
            db.run('PRAGMA query_only = ON');
            db.run('PRAGMA temp_store = MEMORY');
            db.run('PRAGMA cache_size = -65536');
            db.run('PRAGMA mmap_size = 268435456');
            db.query('SELECT 1 FROM sqlite_master LIMIT 1').get();
            const found = db.query<{ user_version: number }, []>('PRAGMA user_version').get();
            checkVersion(path, found?.user_version ?? 0);
            return db;
        } catch (error) {
            db?.close();
            if (error instanceof CatalogError) throw error;
            cause = error;
        }
    }
    throw new CatalogError(`cannot read ${path}: ${(cause as Error).message}`, { cause });
}

function checkVersion(path: string, version: number): void {
    if (version === SCHEMA_VERSION) return;
    if (version === 0) throw new CatalogError(`${path} is not a vkbackup catalog`);
    throw new CatalogError(
        version > SCHEMA_VERSION
            ? `${path} has schema ${version}, but this viewer knows ${SCHEMA_VERSION}; update the viewer`
            : `${path} has the old schema ${version}; run \`vkbackup index\` once to upgrade it`,
    );
}

/** The current connection. It is replaced when the catalog file is. */
export class Catalog {
    #db: Database | null = null;
    #openedAs = '';

    constructor(readonly path: string) {}

    /** Changes whenever the catalog does. */
    stamp(): string {
        return [this.path, `${this.path}-wal`]
            .map((file) => {
                const stat = statSync(file, { throwIfNoEntry: false });
                return stat ? `${stat.ino}:${stat.mtimeMs}:${stat.size}` : '-';
            })
            .join('|');
    }

    /** Changes when the file is replaced, but not when it is written to. */
    file(): string {
        return String(statSync(this.path, { throwIfNoEntry: false })?.ino);
    }

    /** `db.query()` keeps prepared statements, so use constant SQL and bind everything else. */
    get db(): Database {
        const stamp = this.stamp();
        if (!this.#db || stamp !== this.#openedAs) {
            const next = openCatalog(this.path);
            this.#db?.close();
            this.#db = next;
            this.#openedAs = stamp;
        }
        return this.#db;
    }

    /** A second connection, for long scans that give way to other requests. */
    fork(): Database {
        return openCatalog(this.path);
    }

    close(): void {
        this.#db?.close();
        this.#db = null;
    }
}
