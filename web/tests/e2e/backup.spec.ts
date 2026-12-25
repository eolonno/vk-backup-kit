import { request as httpRequest } from 'node:http';
import { expect, test } from '@playwright/test';
import { LOGIN_URL } from '../../playwright.config.ts';

const login = { Authorization: `Basic ${Buffer.from('me:right').toString('base64')}` };
const JOB = { action: 'verify' };

test('without a login nobody can start a job', async ({ request, baseURL }) => {
    const info = await request.get('/api/v1/backup');
    expect(await info.json()).toEqual({ access: 'no_login', status: null });
    expect(await (await request.get('/api/v1/backup/runs')).json()).toEqual({ runs: [] });
    for (const path of ['jobs', 'plan', 'schedule', 'stop', 'upload']) {
        const reply = await request.post(`/api/v1/backup/${path}`, {
            headers: { Origin: baseURL! },
            data: JOB,
        });
        expect(reply.status()).toBe(403);
    }
});

test('the page explains how to set a login', async ({ page }) => {
    await page.goto('/backup');
    await expect(page.getByText('Set a login first')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Import now' })).toHaveCount(0);
});

test('jobs need the login, this site and JSON', async ({ request }) => {
    const post = async (headers: Record<string, string>, data: object | string = JOB) =>
        (await request.post(`${LOGIN_URL}/api/v1/backup/jobs`, { headers, data })).status();
    const here = { Origin: LOGIN_URL };
    expect(await post(here)).toBe(401);
    expect(await post(login)).toBe(403);
    expect(await post({ ...login, Origin: 'http://evil.example' })).toBe(403);
    expect(await post({ ...login, ...here, 'Sec-Fetch-Site': 'cross-site' })).toBe(403);
    expect(await post({ ...login, ...here, 'Content-Type': 'text/xml' }, 'x')).toBe(415);
    expect(await post({ ...login, ...here }, { action: 'serve' })).toBe(400);
    expect(await post({ ...login, ...here })).toBe(502); // allowed, but there is no worker
});

test('a schedule needs the login and this site', async ({ request, baseURL }) => {
    const none = await request.get(`${baseURL}/api/v1/backup/schedule`);
    expect(await none.json()).toBeNull(); // no login is set there
    const url = `${LOGIN_URL}/api/v1/backup/schedule`;
    const here = { Origin: LOGIN_URL };
    const post = async (headers: Record<string, string>, data = {}) =>
        (await request.post(url, { headers, data })).status();
    expect(await post(here)).toBe(401);
    expect(await post(login)).toBe(403);
    expect(await post({ ...login, Origin: 'http://evil.example' })).toBe(403);
    expect(await post({ ...login, ...here }, { fetch: {} })).toBe(400);
    expect(await post({ ...login, ...here })).toBe(502); // allowed, but there is no worker
    expect((await request.get(url)).status()).toBe(401);
    expect((await request.get(url, { headers: login })).status()).toBe(502);
    const reply = await request.delete(url, { headers: { ...login, ...here }, data: {} });
    expect(reply.status()).toBe(405);
    expect(reply.headers()['allow']).toBe('GET, HEAD, POST');
});

test('an upload needs the login, this site, a type and a length', async ({ request }) => {
    const post = async (headers: Record<string, string>, data = Buffer.from('PK')) =>
        (await request.post(`${LOGIN_URL}/api/v1/backup/upload`, { headers, data })).status();
    const zip = { 'Content-Type': 'application/zip' };
    const here = { Origin: LOGIN_URL };
    expect(await post({ ...zip, ...here })).toBe(401);
    expect(await post({ ...zip, ...login })).toBe(403);
    expect(await post({ ...zip, ...login, Origin: 'http://evil.example' })).toBe(403);
    expect(await post({ ...login, ...here, 'Content-Type': 'text/xml' })).toBe(415);
    expect(await post({ ...zip, ...login, ...here }, Buffer.alloc(0))).toBe(400);
    expect(await post({ ...zip, ...login, ...here })).toBe(502); // allowed, but there is no worker
});

test('only an upload may be large', async ({ request }) => {
    const headers = { ...login, Origin: LOGIN_URL };
    const data = { action: 'verify', more: 'x'.repeat(600_000) };
    const reply = await request.post(`${LOGIN_URL}/api/v1/backup/jobs`, { headers, data });
    expect(reply.status()).toBe(413);
});

test('the limit also holds without a length', async () => {
    const status = await new Promise<number | undefined>((resolve, reject) => {
        const headers = { ...login, Origin: LOGIN_URL, 'Content-Type': 'application/json' };
        const post = httpRequest(
            `${LOGIN_URL}/api/v1/backup/jobs`,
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

test('everything else stays read-only', async ({ request }) => {
    const headers = { ...login, Origin: LOGIN_URL };
    for (const path of ['/', '/api/v1/chats', '/api/v1/backup']) {
        const reply = await request.post(LOGIN_URL + path, { headers, data: {} });
        expect(reply.status()).toBe(405);
        expect(await reply.json()).toMatchObject({ error: 'this site is read-only' });
    }
    const reply = await request.delete(`${LOGIN_URL}/api/v1/backup/jobs`, { headers, data: {} });
    expect(reply.status()).toBe(405);
    expect(reply.headers()['allow']).toBe('POST');
});
