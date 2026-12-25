import { request as httpRequest } from 'node:http';
import { expect, test } from '@playwright/test';

/** The site of these tests has the address of a worker that is not there. */
const JOB = { action: 'verify' };

test('works without a login', async ({ request, page }) => {
    const page1 = await request.get('/');
    expect(page1.status()).toBe(200);
    expect(page1.headers()['www-authenticate']).toBeUndefined();
    await page.goto('/backup');
    await expect(page.getByText('The worker does not answer')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Import now' })).toBeDisabled();
});

test('jobs need this site and JSON', async ({ request, baseURL }) => {
    const here = { Origin: baseURL! };
    const post = async (headers: Record<string, string>, data: object | string = JOB) =>
        (await request.post('/api/v1/backup/jobs', { headers, data })).status();
    expect(await post({})).toBe(403);
    expect(await post({ Origin: 'http://evil.example' })).toBe(403);
    expect(await post({ ...here, 'Sec-Fetch-Site': 'cross-site' })).toBe(403);
    expect(await post({ ...here, 'Content-Type': 'text/xml' }, 'x')).toBe(415);
    expect(await post(here, { action: 'serve' })).toBe(400);
    expect(await post(here)).toBe(502); // allowed, but there is no worker
});

test('every address that changes something refuses other websites', async ({
    request,
    baseURL,
}) => {
    for (const path of ['jobs', 'plan', 'schedule', 'stop', 'upload'])
        for (const headers of [
            {},
            { Origin: 'http://evil.example' },
            { Origin: 'null' }, // a sandboxed frame
            { Origin: 'http://127.0.0.1:1' }, // another service on this computer
            { Origin: baseURL!, 'Sec-Fetch-Site': 'cross-site' },
            { Origin: baseURL!, 'Sec-Fetch-Site': 'same-site' },
            { Origin: baseURL!, 'Sec-Fetch-Site': 'none' },
            // Its own name, pointed at this server (DNS rebinding).
            { Origin: 'http://evil.example', Host: 'evil.example' },
            {
                Origin: 'http://evil.example',
                Host: 'evil.example',
                'Sec-Fetch-Site': 'same-origin',
            },
        ] as Record<string, string>[]) {
            const reply = await request.post(`/api/v1/backup/${path}`, { headers, data: JOB });
            expect(reply.status(), `${path} ${JSON.stringify(headers)}`).toBe(403);
        }
});

test('nothing can be read under a foreign name', async ({ request }) => {
    const headers = { Host: 'evil.example' };
    for (const path of ['/', '/api/v1/chats', '/api/v1/backup', '/api/v1/backup/schedule'])
        expect((await request.get(path, { headers })).status(), path).toBe(403);
    expect((await request.get('/healthz', { headers })).status()).toBe(200);
});

test('a schedule needs this site', async ({ request, baseURL }) => {
    const url = '/api/v1/backup/schedule';
    const here = { Origin: baseURL! };
    const post = async (headers: Record<string, string>, data = {}) =>
        (await request.post(url, { headers, data })).status();
    expect(await post({})).toBe(403);
    expect(await post(here, { fetch: {} })).toBe(400);
    expect(await post(here)).toBe(502); // allowed, but there is no worker
    expect((await request.get(url)).status()).toBe(502);
    const reply = await request.delete(url, { headers: here, data: {} });
    expect(reply.status()).toBe(405);
    expect(reply.headers()['allow']).toBe('GET, HEAD, POST');
});

test('an upload needs this site, a type and a length', async ({ request, baseURL }) => {
    const post = async (headers: Record<string, string>, data = Buffer.from('PK')) =>
        (await request.post('/api/v1/backup/upload', { headers, data })).status();
    const zip = { 'Content-Type': 'application/zip' };
    const here = { Origin: baseURL! };
    expect(await post(zip)).toBe(403);
    expect(await post({ ...here, 'Content-Type': 'text/xml' })).toBe(415);
    expect(await post({ ...zip, ...here }, Buffer.alloc(0))).toBe(400);
    expect(await post({ ...zip, ...here })).toBe(502); // allowed, but there is no worker
});

test('only an upload may be large', async ({ request, baseURL }) => {
    const data = { action: 'verify', more: 'x'.repeat(600_000) };
    const headers = { Origin: baseURL! };
    const reply = await request.post('/api/v1/backup/jobs', { headers, data });
    expect(reply.status()).toBe(413);
});

test('the limit also holds without a length', async ({ baseURL }) => {
    const status = await new Promise<number | undefined>((resolve, reject) => {
        const headers = { Origin: baseURL!, 'Content-Type': 'application/json' };
        const post = httpRequest(
            `${baseURL}/api/v1/backup/jobs`,
            { method: 'POST', headers },
            (reply) => {
                reply.resume();
                resolve(reply.statusCode);
            },
        );
        post.on('error', reject);
        post.write('{"action":"verify","more":"'); // in parts, so there is no Content-Length
        post.write('x'.repeat(600_000));
        post.end('"}');
    });
    expect(status).toBe(413);
});

test('everything else stays read-only', async ({ request, baseURL }) => {
    const headers = { Origin: baseURL! };
    for (const path of ['/', '/api/v1/chats', '/api/v1/backup']) {
        const reply = await request.post(path, { headers, data: {} });
        expect(reply.status()).toBe(405);
        expect(await reply.json()).toMatchObject({ error: 'this site is read-only' });
    }
    const reply = await request.delete('/api/v1/backup/jobs', { headers, data: {} });
    expect(reply.status()).toBe(405);
    expect(reply.headers()['allow']).toBe('POST');
});
