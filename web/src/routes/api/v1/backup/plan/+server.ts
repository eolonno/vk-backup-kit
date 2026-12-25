import { handle, readJson } from '#lib/server/http/api.ts';
import { NotFound } from '#lib/server/errors.ts';

/** Changes nothing, but costs the worker some work, so `hooks.server.ts` treats it like a job. */
export const POST = handle(async ({ request }, { worker }) => {
    if (!worker) throw new NotFound('there is no worker that takes jobs');
    return Response.json(await worker.plan(await readJson(request), request.signal));
});
