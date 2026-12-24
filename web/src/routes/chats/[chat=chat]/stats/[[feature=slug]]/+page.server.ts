import { getApp } from '#lib/server/app.ts';
import { loadFeature } from '#lib/server/features.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ params }) => ({
    feature: await loadFeature(await getApp(), 'chat', params.feature, params.chat),
});
