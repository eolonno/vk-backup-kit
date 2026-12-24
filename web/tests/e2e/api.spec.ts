import { expect, test } from '@playwright/test';

const ALICE = 2002;

async function media(request: import('@playwright/test').APIRequestContext, kind: string) {
    const response = await request.get(`/api/v1/chats/${ALICE}/media?kind=${kind}`);
    const { items } = await response.json();
    return items as { file: { sha256: string; ext: string; size: number } }[];
}

test('serves chats, pages and errors as JSON', async ({ request }) => {
    const { chats } = await (await request.get('/api/v1/chats')).json();
    expect(chats).toHaveLength(5);

    const page = await (await request.get(`/api/v1/chats/${ALICE}/messages?limit=10`)).json();
    expect(page.messages).toHaveLength(10);
    expect(page.older).toBe(true);

    for (const [path, status] of [
        ['/api/v1/chats/42/messages', 404],
        ['/api/v1/chats/abc', 404],
        [`/api/v1/chats/${ALICE}/messages?before=1&after=2`, 400],
        [`/api/v1/chats/${ALICE}/messages?before=nope`, 404],
        ['/api/v1/search?q=a&chat=x', 400],
        ['/api/v1/stats/nope', 404],
        [`/api/v1/media/${'0'.repeat(64)}`, 404],
        ['/api/v1/media/..%2f..%2fetc', 404],
        ['/chats/42', 404],
    ] as const) {
        const response = await request.get(path);
        expect(response.status(), path).toBe(status);
    }
});

test('does not answer under a foreign name', async ({ request }) => {
    const headers = { Host: 'evil.example' };
    for (const path of ['/', '/api/v1/chats', `/chats/${ALICE}`])
        expect((await request.get(path, { headers })).status(), path).toBe(403);
    expect((await request.get('/healthz', { headers })).status()).toBe(200);
});

test('only reads, and sends strict headers', async ({ request }) => {
    for (const method of ['POST', 'PUT', 'PATCH', 'DELETE']) {
        const response = await request.fetch('/api/v1/chats', { method, data: {} });
        expect(response.status(), method).toBe(405);
    }
    const headers = (await request.get('/')).headers();
    expect(headers['content-security-policy']).toMatch(/script-src 'self' 'nonce-[^']+'/);
    expect(headers['content-security-policy']).toContain("default-src 'none'");
    expect(headers['x-content-type-options']).toBe('nosniff');
    expect(headers['cache-control']).toBe('no-store');
});

test('delivers files in ranges, with caching', async ({ request }) => {
    const [video] = await media(request, 'video');
    const url = `/api/v1/media/${video!.file.sha256}`;
    const part = await request.get(url, { headers: { Range: 'bytes=100-199' } });
    expect(part.status()).toBe(206);
    expect(part.headers()['content-range']).toBe(`bytes 100-199/${video!.file.size}`);
    expect(await part.body()).toHaveLength(100);

    const beyond = await request.get(url, { headers: { Range: 'bytes=999999999-' } });
    expect(beyond.status()).toBe(416);

    const { etag } = part.headers();
    const again = await request.get(url, { headers: { 'If-None-Match': etag! } });
    expect(again.status()).toBe(304);
    expect(part.headers()['cache-control']).toContain('immutable');

    const head = await request.head(url);
    expect(head.headers()['content-length']).toBe(String(video!.file.size));
});

test('never shows documents that could run scripts', async ({ request }) => {
    const files = await media(request, 'other');
    const html = files.find((item) => item.file.ext === 'html')!;
    const headers = (await request.get(`/api/v1/media/${html.file.sha256}`)).headers();
    expect(headers['content-type']).toBe('application/octet-stream');
    expect(headers['content-disposition']).toMatch(/^attachment; filename="[0-9a-f]{16}\.html"$/);
    expect(headers['content-security-policy']).toContain('sandbox');
});

test('makes thumbnails in known sizes', async ({ request }) => {
    const photos = await media(request, 'photo');
    const url = `/api/v1/thumbs/${photos[0]!.file.sha256}`;
    const thumb = await request.get(`${url}?size=320`);
    expect(thumb.headers()['content-type']).toBe('image/webp');
    expect((await request.get(`${url}?size=5000`)).status()).toBe(400);
});
