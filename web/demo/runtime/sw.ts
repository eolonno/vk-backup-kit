/// <reference lib="webworker" />
import './env.ts';
import sqlite3InitModule, { type Sqlite3Static } from '@sqlite.org/sqlite-wasm';
import { create_server } from '#server/index.js';
import { manifest } from '#server/manifest.js';
import { useSqlite } from './sqlite.ts';
import { CATALOG, DIMENSIONS, files, ROOT } from './state.ts';

/**
 * Runs the server of the web app in the browser, as a service worker: it answers the requests of
 * the pages that a server would get. The host only has to deliver files.
 *
 * Like a proxy, it removes the path under which the demo lives before it passes a request on.
 */
declare const self: ServiceWorkerGlobalScope;
/** Set by `build.ts`: changes with every file that `KEPT` names. */
declare const VERSION: string;
/** Files that belong to this version. The pages must not mix them with those of a newer one. */
declare const KEPT: string[];

const BASE = new URL('./', self.location.href);
/** With the path, because all sites of a host share their caches. */
const PREFIX = `vkbackup-demo-${BASE.pathname}`;
const NAME = `${PREFIX}files-${VERSION}`;
const at = (path: string) => new URL(path, BASE).href;

async function kept(path: string): Promise<Response> {
    const cache = await caches.open(NAME);
    const found = await cache.match(at(path));
    if (found) return found;
    // The browser can remove the cache when it needs space.
    const response = await fetch(at(path));
    if (!response.ok) throw new Error(`cannot load ${path}: ${response.status}`);
    await cache.put(at(path), response.clone());
    return response;
}

/** Packed by the build, because not every host does it. Some unpack such files by themselves. */
async function unpacked(path: string): Promise<Uint8Array> {
    const data = new Uint8Array(await (await kept(path)).arrayBuffer());
    if (data[0] !== 0x1f || data[1] !== 0x8b) return data;
    const stream = new Blob([data]).stream().pipeThrough(new DecompressionStream('gzip'));
    return new Uint8Array(await new Response(stream).arrayBuffer());
}

/** With the file that is already here. By default SQLite would load it once more. */
function startSqlite(wasm: Uint8Array): Promise<Sqlite3Static> {
    const init = sqlite3InitModule as (options: object) => Promise<Sqlite3Static>;
    return new Promise((resolve, reject) => {
        const instantiateWasm = (
            imports: WebAssembly.Imports,
            done: (instance: WebAssembly.Instance) => void,
        ) => {
            WebAssembly.instantiate(wasm as BufferSource, imports)
                .then(({ instance }) => done(instance))
                .catch(reject); // SQLite would wait for ever
        };
        init({ instantiateWasm }).then(resolve, reject);
    });
}

async function start() {
    const [wasm, catalog, dimensions, sizes] = await Promise.all([
        unpacked('demo-data/sqlite3.wasm.gz'),
        unpacked('demo-data/catalog.sqlite.gz'),
        unpacked('demo-data/dimensions.sqlite.gz'),
        kept('demo-data/files.json').then((r) => r.json() as Promise<Record<string, number>>),
    ]);
    for (const [path, size] of Object.entries(sizes)) files.sizes.set(`${ROOT}/${path}`, size);
    files.sizes.set(CATALOG, catalog.byteLength);
    files.databases.set(CATALOG, catalog);
    files.databases.set(DIMENSIONS, dimensions);
    files.load = async (path) => {
        const response = await fetch(at(`demo-data${path.slice(ROOT.length)}`));
        if (!response.ok) throw new Error(`cannot load a file: ${response.status}`);
        return response;
    };
    useSqlite(await startSqlite(wasm));
    const server = create_server(manifest);
    await server.init({ env: {} });
    return server;
}

let server: ReturnType<typeof start> | undefined;

function getServer(): ReturnType<typeof start> {
    server ??= start();
    server.catch(() => (server = undefined)); // the next request tries again
    return server;
}

/** Undefined also in browsers that do not show cookies to service workers. */
async function languageCookie(): Promise<string | undefined> {
    const { cookieStore } = self as unknown as {
        cookieStore?: { get(name: string): Promise<{ value: string } | null> };
    };
    return (await cookieStore?.get(LANGUAGE_COOKIE).catch(() => null))?.value;
}

/** The request as a proxy in front of the server would pass it on. */
async function passOn(request: Request, url: URL): Promise<Request> {
    const target = new URL(url);
    target.pathname = `/${url.pathname.slice(BASE.pathname.length)}`;
    const reads = request.method === 'GET' || request.method === 'HEAD';
    const body = reads ? undefined : await request.arrayBuffer();
    const next = new Request(target, {
        method: request.method,
        body,
        signal: request.signal,
    });
    // Service workers do not see all headers. The site checks some of these before it changes
    // something, and `Headers` of a request would refuse them. Only its own pages get this far.
    const headers = new Headers(request.headers);
    headers.set('Host', 'localhost');
    headers.set('Sec-Fetch-Site', 'same-origin');
    headers.set('Accept-Language', navigator.languages.join(','));
    const chosen = await languageCookie();
    if (chosen) headers.set('Cookie', `${LANGUAGE_COOKIE}=${chosen}`);
    headers.delete('Accept-Encoding');
    Object.defineProperty(next, 'headers', { value: headers });
    // Firefox does not have it, and the server reads it.
    if (body && !next.body) Object.defineProperty(next, 'body', { value: new Response(body).body });
    return next;
}

const NOTES = {
    en: ['Demo with made-up data', 'See the project on GitHub'],
    ru: ['Демо с вымышленными данными', 'Проект на GitHub'],
};
/** As in `src/lib/i18n/language.ts`, which is for pages. */
const LANGUAGE_COOKIE = 'vkbackup.lang';
const REPOSITORY = 'https://github.com/eolonno/vk-backup-kit';

async function withNote(response: Response): Promise<Response> {
    const html = await response.text();
    const [text, more] = NOTES[html.includes('<html lang="ru"') ? 'ru' : 'en'];
    const note = `<aside id="demo-note">${text} <a href="${REPOSITORY}" rel="noreferrer">${more}</a></aside>`;
    const style = `<link rel="stylesheet" href="${BASE.pathname}demo.css">`;
    return new Response(
        html.replace('</head>', () => `${style}</head>`).replace('</body>', () => `${note}</body>`),
        response,
    );
}

/** Straight from the host: the server handles one request after the other, and a gallery has many. */
async function thumbnail(url: URL): Promise<Response | null> {
    const sha = /\/api\/v1\/thumbs\/([0-9a-f]{64})$/.exec(url.pathname)?.[1];
    if (!sha) return null;
    const name = `${sha.slice(0, 2)}/${sha}-${url.searchParams.get('size') ?? 320}.webp`;
    const response = await fetch(at(`demo-data/cache/thumbs/${name}`));
    return response.ok ? response : null;
}

async function answer(request: Request, url: URL): Promise<Response> {
    try {
        const small = await thumbnail(url);
        if (small) return small;
        const running = await getServer();
        const response = await running.respond(await passOn(request, url), {
            getClientAddress: () => '127.0.0.1',
        });
        const location = response.headers.get('Location');
        if (location) {
            // The browser does not know the address of an answer that was made here.
            const headers = new Headers(response.headers);
            headers.set('Location', new URL(location, url).href);
            return new Response(null, { status: response.status, headers });
        }
        const isPage = response.headers.get('Content-Type')?.startsWith('text/html');
        return isPage ? await withNote(response) : response;
    } catch (error) {
        console.error(error);
        if (request.mode !== 'navigate')
            return Response.json({ error: 'the demo cannot load its data' }, { status: 503 });
        const page =
            '<!doctype html><html lang="en"><meta charset="utf-8"><title>VK backup demo</title>' +
            '<p>The demo cannot load its data. Check your connection, then <a href="">try again</a>.';
        return new Response(page, { status: 503, headers: { 'Content-Type': 'text/html' } });
    }
}

self.addEventListener('install', (event) => {
    event.waitUntil(
        (async () => {
            const known = await caches.has(NAME);
            const cache = await caches.open(NAME);
            try {
                await cache.addAll(
                    KEPT.map((path) => new Request(at(path), { cache: 'no-cache' })),
                );
            } catch (error) {
                // Or `activate` would later take it for the version before, and delete the real one.
                if (!known) await caches.delete(NAME);
                throw error;
            }
            await self.skipWaiting();
        })(),
    );
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        (async () => {
            // Pages that are still open may need files of the version before this one.
            const names = (await caches.keys()).filter((name) =>
                name.startsWith(`${PREFIX}files-`),
            );
            const old = names.filter((name) => name !== NAME).slice(0, -1);
            await Promise.all(old.map((name) => caches.delete(name)));
            await self.clients.claim();
        })(),
    );
});

self.addEventListener('fetch', (event) => {
    const { request } = event;
    const url = new URL(request.url);
    if (url.origin !== BASE.origin || !url.pathname.startsWith(BASE.pathname)) return;
    const path = url.pathname.slice(BASE.pathname.length);
    // Always from the host: pages compare it with their own version.
    if (path === '_app/version.json') return;
    if (path.startsWith('_app/'))
        event.respondWith(caches.match(request).then((found) => found ?? fetch(request)));
    else if (!/^(?:demo-data\/|demo\.|sw\.js$|icon\.svg$)/.test(path))
        event.respondWith(answer(request, url));
});
