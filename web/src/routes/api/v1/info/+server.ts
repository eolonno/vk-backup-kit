import { api } from '#lib/server/http/api.ts';

export const GET = api((_event, app) => app.chats.info());
