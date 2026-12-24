import { existsSync, readFileSync } from 'node:fs';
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

    constructor(
        private readonly source: Catalog,
        private readonly statusFile: string | null,
    ) {}

    catalog(): CatalogState {
        if (!existsSync(this.source.path)) return 'missing';
        try {
            this.source.db.query('SELECT 1 FROM conversations LIMIT 1').get();
            return 'ready';
        } catch (error) {
            // The setup page asks every few seconds, so the same problem is logged once.
            const { message } = error as Error;
            if (message !== this.#logged) log.error('cannot read the catalog', { error });
            this.#logged = message;
            return 'broken';
        }
    }

    info(now = Date.now()): SetupInfo {
        return { catalog: this.catalog(), worker: this.#worker(now) };
    }

    #worker(now: number): WorkerStatus | null {
        if (!this.statusFile) return null;
        const silent: WorkerStatus = { state: 'silent', progress: null };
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
        };
    }
}
