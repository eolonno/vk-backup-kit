import { afterAll, beforeEach, describe, expect, test } from 'bun:test';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { sameOrigin } from '../http/origin.ts';
import { WorkerClient } from './worker.ts';

const root = mkdtempSync(join(tmpdir(), 'vkw-'));
const socket = join(root, 's');
let answer: () => Response | Promise<Response>;
let seen: { method: string; path: string; body: string }[] = [];
const server = Bun.serve({
    unix: socket,
    async fetch(request) {
        const { pathname } = new URL(request.url);
        seen.push({ method: request.method, path: pathname, body: await request.text() });
        return answer();
    },
});
afterAll(async () => {
    await server.stop(true);
    rmSync(root, { recursive: true, force: true });
});
beforeEach(() => {
    seen = [];
});

const STATUS = {
    version: '0.1.0',
    state: 'fetching',
    error: null,
    started_at: '2026-01-01T00:00:00+00:00',
    updated_at: '2026-01-01T00:00:05+00:00',
    progress: { command: 'fetch', done: 3, total: 10 },
    counts: { conversations: 4, messages: 6, attachments: 10 },
    job: { id: 2, action: 'fetch' },
    last_job: { id: 1, action: 'import', result: 'done', finished_at: '2026-01-01T00:00:00+00:00' },
};

describe('the worker', () => {
    const worker = new WorkerClient(socket, 300);

    test('tells what it does', async () => {
        answer = () => Response.json({ ...STATUS, later: 'unknown fields are left out' });
        expect(await worker.status()).toEqual({
            version: '0.1.0',
            state: 'fetching',
            error: null,
            startedAt: '2026-01-01T00:00:00+00:00',
            progress: { done: 3, total: 10 },
            job: { id: 2, action: 'fetch' },
            lastJob: {
                id: 1,
                action: 'import',
                result: 'done',
                finishedAt: '2026-01-01T00:00:00+00:00',
            },
        });
    });

    test('has not looked at anything right after its start', async () => {
        answer = () =>
            Response.json({
                state: 'starting',
                error: null,
                version: '1',
                job: null,
                last_job: null,
            });
        expect(await worker.status()).toMatchObject({ state: 'starting', progress: null });
    });

    test('lists its runs', async () => {
        const run = { command: 'fetch', started_at: 'a', finished_at: null, result: 'running' };
        answer = () => Response.json({ runs: [run] });
        expect(await worker.runs()).toEqual([
            { command: 'fetch', startedAt: 'a', finishedAt: null, result: 'running' },
        ]);
    });

    test('gets jobs with checked parameters only', async () => {
        answer = () => Response.json({ ok: true }, { status: 202 });
        await worker.start({ action: 'fetch', kinds: ['photo'] });
        await worker.start({ action: 'verify' });
        await worker.stop();
        expect(seen.map(({ method, path, body }) => [method, path, body])).toEqual([
            ['POST', '/jobs', '{"action":"fetch","kinds":["photo"]}'],
            ['POST', '/jobs', '{"action":"verify"}'],
            ['POST', '/stop', '{}'],
        ]);
        seen = [];
        for (const bad of [
            null,
            [],
            {},
            { action: 'serve' },
            { action: 'fetch', session: true },
            { action: 'fetch', kinds: ['--session'] },
            { action: 'fetch', kinds: 'photo' },
            { action: 'verify', kinds: ['photo'] },
        ])
            await expect(worker.start(bad)).rejects.toMatchObject({ status: 400 });
        expect(seen).toEqual([]);
    });

    test('says why a job is not possible now', async () => {
        answer = () => Response.json({ error: 'busy' }, { status: 409 });
        await expect(worker.stop()).rejects.toMatchObject({ status: 409, message: 'busy' });
        answer = () => Response.json({ error: '/home/me/secret' }, { status: 409 });
        await expect(worker.stop()).rejects.toMatchObject({ status: 502 });
    });

    test('may be broken, slow or away', async () => {
        for (const bad of [
            () => new Response('<html>'),
            () => Response.json({ state: 5 }),
            () => Response.json({}, { status: 500 }),
            () => Bun.sleep(2000).then(() => Response.json(STATUS)),
        ]) {
            answer = bad;
            await expect(worker.status()).rejects.toMatchObject({ status: 502 });
        }
        const away = new WorkerClient(join(root, 'none'));
        await expect(away.status()).rejects.toMatchObject({ status: 502 });
    });
});

test('requests that change something come from the site itself', () => {
    const from = (headers: Record<string, string>) =>
        sameOrigin(new Headers({ Host: 'nas:8080', ...headers }));
    expect(from({ Origin: 'http://nas:8080' })).toBe(true);
    expect(from({ Origin: 'http://NAS:8080' })).toBe(true);
    expect(from({ 'Sec-Fetch-Site': 'same-origin', Origin: 'https://vk.example.org' })).toBe(true);
    expect(from({})).toBe(false);
    expect(from({ Origin: 'null' })).toBe(false);
    expect(from({ Origin: 'http://nas:9090' })).toBe(false);
    expect(from({ Origin: 'http://evil.example' })).toBe(false);
    for (const site of ['cross-site', 'same-site', 'none'])
        expect(from({ 'Sec-Fetch-Site': site, Origin: 'http://nas:8080' })).toBe(false);
});
