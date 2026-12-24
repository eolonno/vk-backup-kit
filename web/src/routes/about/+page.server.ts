import { statSync } from 'node:fs';
import { getApp } from '#lib/server/app.ts';
import { SCHEMA_VERSION } from '#lib/server/db/catalog.ts';
import type { PageServerLoad } from './$types';

interface Run {
    run_id: string;
    command: string;
    started_at: string;
    status: string;
}

export const load: PageServerLoad = async () => {
    const { catalog, clock, config, media, storage } = await getApp();
    const file = statSync(catalog.path);
    const changed = Math.floor(file.mtimeMs / 1000);
    const runs = catalog.db
        .query<Run, []>(
            `SELECT run_id, command, started_at, status FROM runs
             ORDER BY started_at DESC, run_id DESC LIMIT 8`,
        )
        .all()
        .map((run) => {
            const started = Date.parse(run.started_at) / 1000;
            return {
                id: run.run_id,
                command: run.command,
                status: run.status,
                date: Number.isFinite(started) ? clock.date(started) : null,
                time: Number.isFinite(started) ? clock.time(started) : '',
            };
        });
    return {
        catalog: {
            schema: SCHEMA_VERSION,
            size: file.size,
            date: clock.date(changed),
            time: clock.time(changed),
        },
        storage: storage.label,
        cache: media.thumbs.usage,
        login: config.login !== null,
        runs,
    };
};
