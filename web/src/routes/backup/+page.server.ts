import { getApp } from '#lib/server/app.ts';
import type { BackupInfo } from '#lib/types/api.ts';
import type { PageServerLoad } from './$types';

/** The page asks for the status itself, so that a silent worker cannot hold it up. */
export const load: PageServerLoad = async () => {
    const { config, worker } = await getApp();
    const access: BackupInfo['access'] = !worker
        ? 'no_worker'
        : config.login
          ? 'ready'
          : 'no_login';
    return { access };
};
