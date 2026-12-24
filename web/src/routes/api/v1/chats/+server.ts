import { api } from '#lib/server/http/api.ts';

export const GET = api(async (_event, app) => ({ chats: await app.chats.list() }));
