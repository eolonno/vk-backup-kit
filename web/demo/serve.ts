import { join, normalize } from 'node:path';

/**
 * Serves `dist/` like GitHub Pages does: only files, under a path, and `404.html` for the rest.
 * `bun serve.ts [port] [path]`
 */
const [port = '4180', path = '/vk-backup-kit/'] = process.argv.slice(2);
const DIST = join(import.meta.dirname, 'dist');

Bun.serve({
    hostname: '127.0.0.1',
    port: Number(port),
    async fetch(request) {
        const { pathname } = new URL(request.url);
        if (!pathname.startsWith(path)) return new Response('another site', { status: 404 });
        const name = normalize(decodeURIComponent(pathname.slice(path.length)) || 'index.html');
        const file = Bun.file(join(DIST, name));
        if (!name.startsWith('..') && (await file.exists())) return new Response(file);
        return new Response(Bun.file(join(DIST, '404.html')), { status: 404 });
    },
});
console.log(`http://localhost:${port}${path}`);
