import { getApp } from '#lib/server/app.ts';
import type { BackupInfo, BackupRun } from '#lib/types/api.ts';
import type { PageServerLoad } from './$types';

/** A worker that does not answer must not break the page: it asks again by itself. */
export const load: PageServerLoad = async ({ request }) => {
    const { config, worker } = await getApp();
    const access: BackupInfo['access'] = !worker
        ? 'no_worker'
        : config.login
          ? 'ready'
          : 'no_login';
    if (!worker || access !== 'ready') return { access, status: null, runs: [] as BackupRun[] };
    const [status, runs] = await Promise.all([
        worker.status(request.signal).catch(() => null),
        worker.runs(request.signal).catch((): BackupRun[] => []),
    ]);
    return { access, status, runs };
};
