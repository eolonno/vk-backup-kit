import { api } from '#lib/server/http/api.ts';
import type { BackupInfo } from '#lib/types/api.ts';

/** Works without a catalog, so that the first import can be started too. */
export const GET = api(async ({ request }, { config, worker }): Promise<BackupInfo> => {
    if (!worker) return { access: 'no_worker', status: null };
    if (!config.login) return { access: 'no_login', status: null };
    return { access: 'ready', status: await worker.status(request.signal) };
});
