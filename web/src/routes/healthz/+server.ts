import { handle } from '#lib/server/http/api.ts';

/** For monitoring; answers under every host name. */
export const GET = handle(async (_event, app) => {
    if (app.setup.waiting()) return Response.json({ status: 'setup' });
    app.catalog.db.query('SELECT 1 FROM conversations LIMIT 1').get();
    return Response.json({ status: 'ok' });
});
