/**
 * Shows sites under a path of its own, like a reverse proxy that removes the path: the site itself
 * learns nothing about it. `bun tests/fixture/proxy.ts <port> <path>=<port of the site>...`
 */
const [port, ...rules] = process.argv.slice(2);
const sites = rules.map((rule) => rule.split('=') as [string, string]);

Bun.serve({
    hostname: '127.0.0.1',
    port: Number(port),
    async fetch(request) {
        const url = new URL(request.url);
        if (url.pathname === '/healthz') return new Response('ok');
        const site = sites.find(([path]) => url.pathname.startsWith(`${path}/`));
        if (!site) return new Response('outside of the site', { status: 404 });
        const [path, to] = site;
        const target = `http://127.0.0.1:${to}${url.pathname.slice(path.length)}${url.search}`;
        return fetch(target, {
            method: request.method,
            headers: request.headers,
            body: request.body,
            redirect: 'manual',
            decompress: false,
        });
    },
});
