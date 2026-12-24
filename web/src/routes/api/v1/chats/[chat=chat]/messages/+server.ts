import { api } from '#lib/server/http/api.ts';
import { limit, messagePosition } from '#lib/server/http/params.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = api(async ({ params, url }, app) => {
    await app.chats.get(params.chat);
    const query = url.searchParams;
    return app.messages.page(params.chat, limit(query, 60), messagePosition(query));
});
