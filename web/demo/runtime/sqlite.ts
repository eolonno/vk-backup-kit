import type {
    Database as Connection,
    PreparedStatement,
    Sqlite3Static,
} from '@sqlite.org/sqlite-wasm';
import { files } from './state.ts';

/** The part of `bun:sqlite` that the server uses, on SQLite in WebAssembly. */

export const constants = { SQLITE_OPEN_READONLY: 1, SQLITE_OPEN_URI: 64 };

let sqlite: Sqlite3Static;

export function useSqlite(loaded: Sqlite3Static): void {
    sqlite = loaded;
}

type Value = string | number | null;

class Statement {
    /** Idle ones. The same query can run again before the first is read to its end. */
    readonly #idle: PreparedStatement[] = [];

    constructor(
        private readonly db: Connection,
        private readonly sql: string,
    ) {}

    *#rows(args: Value[], asArray: boolean): Generator<unknown> {
        const statement = this.#idle.pop() ?? this.db.prepare(this.sql);
        try {
            if (args.length) statement.bind(args);
            while (statement.step()) yield asArray ? statement.get([]) : statement.get({});
        } finally {
            statement.reset(true);
            this.#idle.push(statement);
        }
    }

    iterate(...args: Value[]): Generator<unknown> {
        return this.#rows(args, false);
    }

    all(...args: Value[]): unknown[] {
        return [...this.#rows(args, false)];
    }

    values(...args: Value[]): unknown[] {
        return [...this.#rows(args, true)];
    }

    get(...args: Value[]): unknown {
        for (const row of this.#rows(args, false)) return row;
        return null;
    }

    run(...args: Value[]): void {
        this.all(...args);
    }

    finalize(): void {
        for (const statement of this.#idle.splice(0)) statement.finalize();
    }
}

export class Database {
    readonly #db: Connection;
    readonly #statements = new Map<string, Statement>();

    /** A path, a `file:` address or `:memory:`. */
    constructor(name: string) {
        const path = name.startsWith('file:') ? decodeURIComponent(new URL(name).pathname) : name;
        const data = files.databases.get(path);
        if (!data && name !== ':memory:') throw new Error(`no database at ${path}`);
        this.#db = new sqlite.oo1.DB(':memory:');
        if (!data) return;
        const { capi, wasm } = sqlite;
        const code = capi.sqlite3_deserialize(
            this.#db.pointer!,
            'main',
            wasm.allocFromTypedArray(data),
            data.byteLength,
            data.byteLength,
            capi.SQLITE_DESERIALIZE_FREEONCLOSE | capi.SQLITE_DESERIALIZE_READONLY,
        );
        this.#db.checkRc(code);
    }

    /** Prepared once for each text, like in Bun. */
    query(sql: string): Statement {
        let statement = this.#statements.get(sql);
        if (!statement) this.#statements.set(sql, (statement = new Statement(this.#db, sql)));
        return statement;
    }

    run(sql: string): void {
        this.#db.exec(sql);
    }

    transaction<T>(work: () => T): () => T {
        return () => this.#db.transaction(work);
    }

    close(): void {
        for (const statement of this.#statements.values()) statement.finalize();
        this.#db.close();
    }
}
