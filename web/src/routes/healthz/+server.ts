import { handle } from '#lib/server/http/api.ts';

/** For monitoring; needs no login. Waiting for the first import is healthy. */
export const GET = handle(async (_event, app) => {
    const state = app.setup.catalog();
    if (state === 'missing') return Response.json({ status: 'setup' });
    app.catalog.db.query('SELECT 1 FROM conversations LIMIT 1').get();
    return Response.json({ status: 'ok' });
});
