import { readFileSync, statSync } from 'node:fs';
import { z } from 'zod';
import type { CatalogState, SetupInfo, WorkerStatus } from '#lib/types/api.ts';
import type { Catalog } from '../db/catalog.ts';
import { log } from '../log/index.ts';

/** `src/vkbackup/worker.py` writes this. States that are added there later show as "busy". */
const schema = z.object({
    version: z.literal(1),
    state: z.string(),
    error: z.string().nullable(),
    updated_at: z.string(),
    progress: z.object({ done: z.number(), total: z.number() }).nullable(),
});
const KNOWN = new Set<string>(['waiting', 'copying', 'importing', 'restoring', 'idle', 'failed']);
const SILENT_MS = 90_000;

/** Whether there is something to show, and what the worker is doing until then. */
export class SetupService {
    #logged = '';
    #seen = false;

    constructor(
        private readonly source: Catalog,
        private readonly statusFile: string | null,
    ) {}

    catalog(): CatalogState {
        try {
            // Unlike `existsSync`, this fails for a folder that may not be read.
            if (!statSync(this.source.path, { throwIfNoEntry: false })) return 'missing';
            const { db } = this.source;
            const chats = !!db.query('SELECT 1 FROM conversations LIMIT 1').get();
            // Without a worker, `vkbackup index` may be writing into this very file. Later imports
            // only add to it, so they do not hide what is already shown.
            const partial = !!db
                .query(
                    `SELECT 1 FROM meta WHERE key = 'import_running' AND NOT EXISTS
                     (SELECT 1 FROM runs WHERE command = 'index' AND status = 'done')`,
                )
                .get();
            if (!this.#seen && (!chats || partial)) return 'importing';
            this.#seen = true;
            this.#logged = '';
            return 'ready';
        } catch (error) {
            // The setup page asks every few seconds, so the same problem is logged once.
            const { message } = error as Error;
            if (message !== this.#logged) log.error('cannot read the catalog', { error });
            this.#logged = message;
            return 'broken';
        }
    }

    /** Waiting for the first import is healthy. Losing a catalog that was there is not. */
    waiting(): boolean {
        return !this.#seen && ['missing', 'importing'].includes(this.catalog());
    }

    info(now = Date.now()): SetupInfo {
        return { catalog: this.catalog(), worker: this.#worker(now) };
    }

    #worker(now: number): WorkerStatus | null {
        if (!this.statusFile) return null;
        const silent: WorkerStatus = {
            state: 'silent',
            progress: null,
            badArchive: false,
            stopped: false,
        };
        let status;
        try {
            status = schema.parse(JSON.parse(readFileSync(this.statusFile, 'utf8')));
        } catch {
            return silent;
        }
        if (!(now - Date.parse(status.updated_at) < SILENT_MS)) return silent;
        const { done, total } = status.progress ?? { done: 0, total: 0 };
        return {
            state: (KNOWN.has(status.state) ? status.state : 'busy') as WorkerStatus['state'],
            progress: total > 0 ? Math.min(1, done / total) : null,
            badArchive: status.error === 'archive',
            stopped: status.error === 'stopped',
        };
    }
}
