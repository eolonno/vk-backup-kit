import type { RequestEvent } from '@sveltejs/kit';
import type { ApiError } from '#lib/types/api.ts';
import { getApp, type App } from '../app.ts';
import { AppError, BadRequest, Busy, isAbort, SettingsError, WorkerError } from '../errors.ts';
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
            if (error instanceof SettingsError) {
                const body: ApiError = { error: error.message, detail: error.detail, requestId };
                return Response.json(body, { status: error.status });
            }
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

const MAX_JSON = 512 << 10;

/**
 * The server itself has no limit, because of the uploads. Not `for await`: leaving that early closes
 * the connection, and the client would never see the answer. SvelteKit reads the rest after it.
 */
async function readLimited(request: Request): Promise<string> {
    const reader = request.body?.getReader();
    if (!reader) return '';
    const decoder = new TextDecoder();
    let [text, size] = ['', 0];
    for (;;) {
        const { done, value } = await reader.read();
        if (done) return text + decoder.decode();
        size += value.byteLength;
        if (size > MAX_JSON) throw new AppError(413, 'the request is too large');
        text += decoder.decode(value, { stream: true });
    }
}

/** Only JSON: a browser asks first before it sends that to another website. */
export async function readJson(request: Request): Promise<unknown> {
    const type = request.headers.get('Content-Type') ?? '';
    if (!/^application\/json(?:;|$)/i.test(type)) throw new AppError(415, 'expected JSON');
    const text = await readLimited(request);
    try {
        return JSON.parse(text) as unknown;
    } catch {
        throw new BadRequest('not valid JSON');
    }
}

export function api<E extends RequestEvent>(
    respond: (event: E, app: App) => unknown,
): (event: E) => Promise<Response> {
    return handle<E>(async (event, app) => Response.json(await respond(event, app)));
}
