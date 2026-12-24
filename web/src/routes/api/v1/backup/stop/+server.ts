import { handle, readJson } from '#lib/server/http/api.ts';
import { NotFound } from '#lib/server/errors.ts';

/** `hooks.server.ts` has checked the login and the origin. */
export const POST = handle(async ({ request }, { worker }) => {
    if (!worker) throw new NotFound('there is no worker that takes jobs');
    await readJson(request);
    await worker.stop();
    return Response.json({ ok: true }, { status: 202 });
});
