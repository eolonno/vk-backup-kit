import { api } from '#lib/server/http/api.ts';
import { limit, mediaKinds, mediaPosition } from '#lib/server/http/params.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = api(async ({ params, url }, app) => {
    await app.chats.get(params.chat);
    const query = url.searchParams;
    const kinds = mediaKinds(query, ['photo', 'video']);
    return app.mediaList.page(params.chat, limit(query, 60), kinds, mediaPosition(query));
});
