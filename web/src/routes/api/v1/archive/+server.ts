import { api } from '#lib/server/http/api.ts';

/** What the archive has next to the chats. */
export const GET = api((_event, app) => app.archive.overview());
