import { api } from '#lib/server/http/api.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = api(({ params }, app) => app.chats.get(params.chat));
