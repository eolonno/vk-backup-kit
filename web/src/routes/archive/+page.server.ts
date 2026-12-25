import { getApp } from '#lib/server/app.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async () => ({
    overview: await (await getApp()).archive.overview(),
});
