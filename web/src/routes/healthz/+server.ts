import { handle } from '#lib/server/http/api.ts';

/** For monitoring; needs no login. */
export const GET = handle(async (_event, app) => {
    app.catalog.db.query('SELECT 1 FROM conversations LIMIT 1').get();
    return Response.json({ status: 'ok' });
});
