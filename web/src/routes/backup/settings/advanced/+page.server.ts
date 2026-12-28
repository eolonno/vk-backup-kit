import { getApp } from '#lib/server/app.ts';
import type { BackupInfo } from '#lib/types/api.ts';
import type { PageServerLoad } from './$types';

/** The page asks for the settings itself, so that a silent worker cannot hold it up. */
export const load: PageServerLoad = async () => {
    const access: BackupInfo['access'] = (await getApp()).worker ? 'ready' : 'no_worker';
    return { access };
};
