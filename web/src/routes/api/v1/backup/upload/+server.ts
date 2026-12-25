import { AppError, BadRequest, NotFound } from '#lib/server/errors.ts';
import { handle } from '#lib/server/http/api.ts';

/** `hooks.server.ts` has checked the login and the origin. The worker checks the file. */
export const POST = handle(async ({ request }, { worker }) => {
    if (!worker) throw new NotFound('there is no worker that takes archives');
    if (request.headers.get('Content-Type') !== 'application/zip')
        throw new AppError(415, 'expected a ZIP file');
    const length = request.headers.get('Content-Length') ?? '';
    if (!request.body || !/^[1-9]\d{0,14}$/.test(length))
        throw new BadRequest('expected a file with a length');
    await worker.upload(request.body, Number(length), request.signal);
    return Response.json({ ok: true }, { status: 202 });
});
