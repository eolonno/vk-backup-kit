import { redirect } from '@sveltejs/kit';
import type { Handle, HandleServerError, ServerInit } from '@sveltejs/kit/hooks';
import { link } from '#lib/links.ts';
import { getApp } from '#lib/server/app.ts';
import { AppError } from '#lib/server/errors.ts';
import { problem } from '#lib/server/http/api.ts';
import { hostAllowed } from '#lib/server/http/host.ts';
import { sameOrigin } from '#lib/server/http/origin.ts';
import { inLanguage, languageOfRequest } from '#lib/server/language.ts';
import { log } from '#lib/server/log/index.ts';

export const init: ServerInit = async () => {
    try {
        const { config, setup, storage } = await getApp();
        log.info('ready', {
            settings: config.settings,
            storage: storage.label,
            timezone: config.timezone,
            catalog: setup.catalog(),
        });
    } catch (error) {
        log.error('cannot start', { reason: (error as Error).message });
        process.exit(1);
    }
};

const HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Cross-Origin-Opener-Policy': 'same-origin',
    'Cross-Origin-Resource-Policy': 'same-origin',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
};
const API_CSP = "default-src 'none'; frame-ancestors 'none'";
/** The addresses that can be read and changed. */
const BOTH = ['/api/v1/backup/schedule', '/api/v1/backup/settings'];
const COMPRESSIBLE = /^(?:text\/html|application\/json|text\/plain)/;

/** The only addresses that take a POST, and only from pages of this site. */
const CHANGING = new Set([
    '/api/v1/backup/jobs',
    '/api/v1/backup/plan',
    ...BOTH,
    '/api/v1/backup/stop',
    '/api/v1/backup/upload',
]);

function allowed(route: string): string {
    if (BOTH.includes(route)) return 'GET, HEAD, POST';
    return CHANGING.has(route) ? 'POST' : 'GET, HEAD';
}

export const handle: Handle = ({ event, resolve }) => {
    const language = languageOfRequest(event);
    const page = () =>
        resolve(event, { transformPageChunk: ({ html }) => html.replace('%lang%', language) });
    return inLanguage(language, () => respond(event, page));
};

async function respond(
    event: Parameters<Handle>[0]['event'],
    page: () => Response | Promise<Response>,
): Promise<Response> {
    const started = performance.now();
    event.locals.requestId = crypto.randomUUID().slice(0, 8);
    let response: Response;
    const reads = event.request.method === 'GET' || event.request.method === 'HEAD';
    const changes = event.request.method === 'POST' && CHANGING.has(event.route.id ?? '');
    if (!reads && !changes)
        response = problem(405, 'this site is read-only', event, {
            Allow: allowed(event.route.id ?? ''),
        });
    else if (!(await knownHost(event)))
        response = problem(
            403,
            'unknown host name; add it to viewer.allowed_hosts or VKBACKUP_VIEWER_ALLOWED_HOSTS',
            event,
        );
    else
        response =
            (changes && !sameOrigin(event.request.headers)
                ? problem(403, 'the request comes from another website', event)
                : null) ??
            (await notReady(event)) ??
            (await compress(event.request, await page()));

    const { headers } = response;
    for (const [name, value] of Object.entries(HEADERS)) headers.set(name, value);
    if (!headers.has('Content-Security-Policy')) headers.set('Content-Security-Policy', API_CSP);
    if (!headers.has('Cache-Control')) headers.set('Cache-Control', 'no-store');
    headers.set('X-Request-Id', event.locals.requestId);
    // The route, not the address: that would contain search texts and chat ids.
    log[event.route.id === '/healthz' ? 'debug' : 'info']('request', {
        requestId: event.locals.requestId,
        method: event.request.method,
        route: event.route.id,
        status: response.status,
        ms: Math.round((performance.now() - started) * 10) / 10,
    });
    return response;
}

/** Otherwise another website could read and start everything through the browser of a visitor. */
async function knownHost(event: Parameters<Handle>[0]['event']): Promise<boolean> {
    if (event.route.id === '/healthz') return true;
    const { allowedHosts } = (await getApp()).config;
    return hostAllowed(event.request.headers.get('Host'), allowedHosts);
}

/** Without a catalog, pages lead to the setup page and the API says why it has nothing. */
async function notReady(event: Parameters<Handle>[0]['event']): Promise<Response | null> {
    const { id } = event.route;
    if (!id || id === '/setup' || id === '/healthz' || id === '/api/v1/setup') return null;
    if (id.startsWith('/api/v1/backup')) return null;
    if ((await getApp()).setup.catalog() === 'ready') return null;
    if (id.startsWith('/api/')) return problem(503, 'the catalog cannot be read', event);
    if (event.isDataRequest) redirect(307, link('/setup')); // SvelteKit turns this into its own format
    return new Response(null, { status: 307, headers: { Location: link('/setup') } });
}

async function compress(request: Request, response: Response): Promise<Response> {
    const { headers } = response;
    if (
        request.method === 'HEAD' ||
        !response.body ||
        headers.has('Content-Encoding') ||
        !COMPRESSIBLE.test(headers.get('Content-Type') ?? '') ||
        !/\bgzip\b/.test(request.headers.get('Accept-Encoding') ?? '')
    )
        return response;
    const body = await response.bytes();
    const next = new Headers(headers);
    next.append('Vary', 'Accept-Encoding');
    if (body.byteLength < 1400)
        return new Response(body, { status: response.status, headers: next });
    const packed = Bun.gzipSync(body, { level: 5 });
    next.set('Content-Encoding', 'gzip');
    next.set('Content-Length', String(packed.byteLength));
    return new Response(packed, { status: response.status, headers: next });
}

export const handleError: HandleServerError = ({ kind, error, event }) => {
    const { requestId } = event.locals;
    if (error instanceof AppError) {
        const { status } = error;
        if (status >= 500) log.warn('page failed', { requestId, route: event.route.id, error });
        // The details of server problems are for the log.
        return { status, message: status >= 500 ? 'unavailable' : error.message, requestId };
    }
    if (kind === 'unknown') log.error('page failed', { requestId, route: event.route.id, error });
    return { requestId };
};
