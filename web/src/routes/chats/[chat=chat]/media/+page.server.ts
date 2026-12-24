import { getApp } from '#lib/server/app.ts';
import { mediaKinds } from '#lib/server/http/params.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ params, url }) => {
    const app = await getApp();
    const kinds = mediaKinds(url.searchParams, ['photo', 'video']);
    return { kinds, page: app.mediaList.page(params.chat, 60, kinds, { at: 'newest' }) };
};
