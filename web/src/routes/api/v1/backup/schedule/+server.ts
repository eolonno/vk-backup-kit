import { NotFound } from '#lib/server/errors.ts';
import { api, handle, readJson } from '#lib/server/http/api.ts';

/** Null without a worker, and if it is too old. */
export const GET = api(async ({ request }, { worker }) =>
    worker ? await worker.schedule(request.signal) : null,
);

/** `hooks.server.ts` has checked the origin. */
export const POST = handle(async ({ request }, { worker }) => {
    if (!worker) throw new NotFound('there is no worker that takes jobs');
    await worker.setSchedule(await readJson(request));
    return Response.json({ ok: true }, { status: 202 });
});
