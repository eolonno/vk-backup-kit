import type { RequestEvent } from '@sveltejs/kit';
import type { ApiError } from '#lib/types/api.ts';
import { getApp, type App } from '../app.ts';
import { AppError, BadRequest, Busy, isAbort, WorkerError } from '../errors.ts';
import { log } from '../log/index.ts';

export function problem(
    status: number,
    error: string,
    event: RequestEvent,
    headers = {},
): Response {
    const body: ApiError = { error, requestId: event.locals.requestId };
    return Response.json(body, { status, headers });
}

/** Answers errors as JSON. Unexpected ones are logged and not described to the client. */
export function handle<E extends RequestEvent>(
    respond: (event: E, app: App) => Promise<Response>,
): (event: E) => Promise<Response> {
    return async (event) => {
        try {
            return await respond(event, await getApp());
        } catch (error) {
            const { requestId } = event.locals;
            if (isAbort(error) || event.request.signal.aborted)
                return new Response(null, { status: 499 });
            if (error instanceof Busy)
                return problem(503, 'too many transfers at once; try again', event, {
                    'Retry-After': '10',
                });
            if (error instanceof AppError) {
                if (error.status >= 500)
                    log.warn('request failed', { requestId, route: event.route.id, error });
                const isPublic = error.status < 500 || error instanceof WorkerError;
                const text = isPublic ? error.message : PUBLIC[error.status];
                return problem(error.status, text ?? 'internal error', event);
            }
            log.error('request failed', { requestId, route: event.route.id, error });
            return problem(500, 'internal error, see the log', event);
        }
    };
}

const PUBLIC: Record<number, string> = {
    502: 'the storage cannot deliver this file',
    503: 'the catalog cannot be read',
};

/** Only JSON: a browser asks first before it sends that to another website. */
export async function readJson(request: Request): Promise<unknown> {
    const type = request.headers.get('Content-Type') ?? '';
    if (!/^application\/json(?:;|$)/i.test(type)) throw new AppError(415, 'expected JSON');
    try {
        return await request.json();
    } catch {
        throw new BadRequest('not valid JSON');
    }
}

export function api<E extends RequestEvent>(
    respond: (event: E, app: App) => unknown,
): (event: E) => Promise<Response> {
    return handle<E>(async (event, app) => Response.json(await respond(event, app)));
}
