import { api } from '#lib/server/http/api.ts';
import type { BackupInfo } from '#lib/types/api.ts';

/** Works without a catalog, so that the first import can be started too. */
export const GET = api(async ({ request }, { worker }): Promise<BackupInfo> => {
    if (!worker) return { access: 'no_worker', status: null };
    return { access: 'ready', status: await worker.status(request.signal) };
});
