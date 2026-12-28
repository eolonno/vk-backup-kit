import { readFileSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, isAbsolute, join, resolve } from 'node:path';
import { ConfigError } from '../errors.ts';

export type Env = Record<string, string | undefined>;
type Table = Record<string, unknown>;

interface Found {
    value: unknown;
    /** The variable or the key, for messages. */
    name: string;
    /** From the file, where values have types and paths are relative to it. */
    inFile: boolean;
}

const isTable = (value: unknown): value is Table =>
    typeof value === 'object' && value !== null && !Array.isArray(value);

const fromHome = (path: string) => path.replace(/^~(?=\/|$)/, homedir());

/** Single values by the names of their variables and by their key in `vkbackup.toml`. */
export class Settings {
    readonly state: 'file' | 'empty' | 'missing' | 'none';
    readonly problems: string[] = [];
    readonly #file: Table;
    readonly #folder: string;
    readonly #ignored = new Set<string>();

    constructor(private readonly env: Env) {
        const path = env.VKBACKUP_CONFIG && fromHome(env.VKBACKUP_CONFIG);
        const file = path ? readToml(path) : null;
        this.state = file
            ? Object.keys(file).length
                ? 'file'
                : 'empty'
            : path
              ? 'missing'
              : 'none';
        this.#file = file ?? {};
        this.#folder = dirname(resolve(path ?? ''));
    }

    problem(name: string, message: string): void {
        const line = `${name}: ${message}`;
        if (!this.problems.includes(line)) this.problems.push(line);
    }

    /** Leaves out a table of the file from now on. */
    ignore(key: string): void {
        this.#ignored.add(key);
    }

    nextToFile(path: string): string {
        const full = fromHome(path);
        return isAbsolute(full) ? full : join(this.#folder, full);
    }

    /** Empty values count as not set. Compose files pass unset variables that way. */
    find(variables: readonly string[], key: string | null): Found | null {
        for (const name of variables)
            if (this.env[name]) return { value: this.env[name], name, inFile: false };
        const value = key === null ? undefined : this.#lookup(key);
        return value === undefined || value === '' ? null : { value, name: key!, inFile: true };
    }

    #lookup(key: string): unknown {
        const parts = key.split('.');
        let node: unknown = this.#file;
        for (const [i, part] of parts.entries()) {
            const at = parts.slice(0, i).join('.');
            if (this.#ignored.has(at)) return undefined;
            if (node === undefined) return undefined;
            if (!isTable(node)) {
                this.problem(at, 'expected a table');
                return undefined;
            }
            node = Object.hasOwn(node, part) ? node[part] : undefined;
        }
        return node;
    }

    text(variables: readonly string[], key: string | null): string | null {
        const found = this.find(variables, key);
        if (!found) return null;
        if (typeof found.value === 'string') return found.value;
        this.problem(found.name, 'expected a string');
        return null;
    }

    path(variables: readonly string[], key: string | null): string | null {
        const value = this.text(variables, key);
        if (value === null) return null;
        return this.find(variables, key)!.inFile ? this.nextToFile(value) : fromHome(value);
    }

    /** From 1. */
    integer(variables: readonly string[], key: string): number | null {
        const found = this.find(variables, key);
        if (!found) return null;
        const value = found.inFile ? found.value : Number(found.value);
        if (Number.isSafeInteger(value) && (value as number) >= 1) return value as number;
        this.problem(found.name, 'expected a whole number from 1');
        return null;
    }

    flag(variables: readonly string[], key: string): boolean | null {
        const found = this.find(variables, key);
        if (!found) return null;
        if (typeof found.value === 'boolean') return found.value;
        if (!found.inFile) {
            const value = (found.value as string).toLowerCase();
            if (['true', '1', 'yes'].includes(value)) return true;
            if (['false', '0', 'no'].includes(value)) return false;
        }
        this.problem(found.name, 'expected true or false');
        return null;
    }

    /** Variables have commas between the items. */
    list(variables: readonly string[], key: string): string[] | null {
        const found = this.find(variables, key);
        if (!found) return null;
        const items = found.inFile ? found.value : (found.value as string).split(',');
        if (Array.isArray(items) && items.every((item) => typeof item === 'string')) return items;
        this.problem(found.name, 'expected an array of strings');
        return null;
    }
}

/** Changes whenever `vkbackup.toml` does. */
export function settingsStamp(env: Env): string {
    if (!env.VKBACKUP_CONFIG) return '';
    try {
        // Unlike `mtimeMs`, `ctimeMs` changes with the permissions too.
        const { ino, mtimeMs, ctimeMs, size } = statSync(fromHome(env.VKBACKUP_CONFIG));
        return `${ino}:${mtimeMs}:${ctimeMs}:${size}`;
    } catch {
        return '-';
    }
}

/** Null if there is no such file. */
function readToml(path: string): Table | null {
    let text: string;
    try {
        text = readFileSync(path, 'utf-8');
    } catch (error) {
        const { code } = error as NodeJS.ErrnoException;
        if (code === 'ENOENT') return null;
        throw new ConfigError(`VKBACKUP_CONFIG: cannot read the file (${code})`);
    }
    try {
        return Bun.TOML.parse(text) as Table;
    } catch {
        // The message of the parser can repeat a password that has no quotes.
        throw new ConfigError(
            'VKBACKUP_CONFIG: the file is not valid TOML; `vkbackup config` tells where',
        );
    }
}
