import { Database } from 'bun:sqlite';
import { createHash } from 'node:crypto';
import { mkdirSync, rmSync, utimesSync } from 'node:fs';
import { join, resolve } from 'node:path';
import type { File } from './media.ts';

/** The schema that the rows here are written for. */
const WRITTEN_FOR = 3;
const SOURCE = resolve(import.meta.dir, '../../../src/vkbackup/catalog.py');

/**
 * Takes the constants out of `catalog.py` without importing it, because that needs packages which
 * are not installed where the site is built.
 */
const READ_SCHEMA = `
import ast, json, sys
wanted, found = {"SCHEMA_VERSION", "TOKENIZER", "SCHEMA"}, {}
for node in ast.parse(open(sys.argv[1], encoding="utf-8").read()).body:
    if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in wanted:
        exec(compile(ast.Module([node], []), sys.argv[1], "exec"), found)
json.dump({"version": found["SCHEMA_VERSION"], "sql": found["SCHEMA"]}, sys.stdout)
`;

function readSchema(): string {
    const run = Bun.spawnSync(['python3', '-c', READ_SCHEMA, SOURCE]);
    if (!run.success) throw new Error(`cannot read the schema in ${SOURCE}: ${run.stderr}`);
    const { version, sql } = JSON.parse(run.stdout.toString()) as { version: number; sql: string };
    if (version !== WRITTEN_FOR)
        throw new Error(
            `catalog.py has schema ${version}, but the demo data is written for ${WRITTEN_FOR}: ` +
                'check the rows in web/demo/data, then change WRITTEN_FOR',
        );
    return sql;
}

export const sha256 = (data: Uint8Array | string): string =>
    createHash('sha256').update(data).digest('hex');

type Value = string | number | null;

/** Writes `catalog.sqlite` and the files of the backup into an empty folder. */
export class Writer {
    readonly catalog: string;
    readonly storage: string;
    readonly #db: Database;
    readonly #known = new Set<string>();

    constructor(out: string) {
        const schema = readSchema(); // before anything is removed
        rmSync(out, { recursive: true, force: true });
        this.storage = join(out, 'backup');
        mkdirSync(this.storage, { recursive: true });
        this.catalog = join(out, 'catalog.sqlite');
        this.#db = new Database(this.catalog, { create: true, strict: true });
        this.#db.run('PRAGMA journal_mode = DELETE');
        this.#db.run('PRAGMA synchronous = OFF');
        this.#db.run(schema);
        this.#db.run('BEGIN');
    }

    /** All columns in their order, or only the named ones. */
    insert(table: string, values: Record<string, Value>): void {
        const names = Object.keys(values);
        const marks = names.map(() => '?').join(', ');
        this.#db
            .query(`INSERT INTO ${table}(${names.join(', ')}) VALUES(${marks})`)
            .run(...Object.values(values));
    }

    /** A file is kept once, however often it was sent. */
    async store(file: File, storedAt: string): Promise<string> {
        const hash = sha256(file.data);
        if (this.#known.has(hash)) return hash;
        this.#known.add(hash);
        const path = `objects/sha256/${hash.slice(0, 2)}/${hash}.${file.ext}`;
        await Bun.write(join(this.storage, path), file.data);
        this.insert('files', {
            sha256: hash,
            size: file.data.byteLength,
            ext: file.ext,
            media_type: file.type,
            capture_iso: null,
        });
        this.insert('stored', {
            sha256: hash,
            backend: 'local:/data/backup',
            path,
            stored_at: storedAt,
        });
        return hash;
    }

    close(changed: Date): void {
        this.#db.run("INSERT INTO message_fts(message_fts) VALUES('rebuild')");
        this.#db.run("INSERT INTO message_fts(message_fts) VALUES('optimize')");
        this.#db.run(`PRAGMA user_version = ${WRITTEN_FOR}`);
        this.#db.run('COMMIT');
        this.#db.run('VACUUM');
        this.#db.close();
        // The app shows this date as the last change.
        utimesSync(this.catalog, changed, changed);
    }
}
