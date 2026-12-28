import { afterAll, beforeEach, describe, expect, test } from 'bun:test';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describeError } from '../log/index.ts';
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
    imports: 3,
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
            imports: 3,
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
        expect(await worker.status()).toMatchObject({
            state: 'starting',
            progress: null,
            imports: null, // from an older worker
        });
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

    test('tells its schedule', async () => {
        const weekly = { every: 'week' as const, on: 1, time: '03:00' };
        const next = { retry: '2026-03-09T03:00:00+03:00' };
        answer = () =>
            Response.json({ schedule: { retry: weekly }, next, timezone: 'UTC+03:00', later: 1 });
        expect(await worker.schedule()).toEqual({
            schedule: { retry: weekly },
            next,
            timezone: 'UTC+03:00',
        });
        expect(seen).toEqual([{ method: 'GET', path: '/schedule', body: '' }]);
    });

    test('an older worker has no schedule', async () => {
        answer = () => Response.json({ error: 'not_found' }, { status: 404 });
        expect(await worker.schedule()).toBeNull();
    });

    test('gets a checked schedule only', async () => {
        answer = () => Response.json({ ok: true }, { status: 202 });
        const daily = { every: 'day', time: '23:59' };
        await worker.setSchedule({});
        await worker.setSchedule({
            retry: { every: 'month', on: 28, time: '03:00' },
            verify: daily,
        });
        expect(seen.map(({ path, body }) => [path, JSON.parse(body)])).toEqual([
            ['/schedule', {}],
            ['/schedule', { retry: { every: 'month', on: 28, time: '03:00' }, verify: daily }],
        ]);
        seen = [];
        for (const bad of [
            null,
            [],
            { fetch: daily },
            { retry: null },
            { retry: { every: 'hour', time: '03:00' } },
            { retry: { every: 'day', time: '3:00' } },
            { retry: { every: 'day', time: '24:00' } },
            { retry: { every: 'day', on: 1, time: '03:00' } },
            { retry: { every: 'week', time: '03:00' } },
            { retry: { every: 'week', on: 8, time: '03:00' } },
            { retry: { every: 'month', on: 29, time: '03:00' } },
            { retry: { ...daily, session: true } },
            JSON.parse('{"__proto__": {"every": "day", "time": "03:00"}}'),
        ])
            await expect(worker.setSchedule(bad)).rejects.toMatchObject({ status: 400 });
        expect(seen).toEqual([]);
    });

    test('passes on the version of the schedule that the page has seen', async () => {
        answer = () => Response.json({ schedule: {}, next: {}, timezone: 'UTC', version: 'v1' });
        expect(await worker.schedule()).toMatchObject({ version: 'v1' });
        seen = [];
        answer = () => Response.json({ ok: true }, { status: 202 });
        const body = { schedule: { verify: { every: 'day', time: '03:00' } }, version: 'v1' };
        await worker.setSchedule(body);
        await worker.setSchedule({ schedule: {}, version: 'v1' });
        expect(seen.map((s) => JSON.parse(s.body))).toEqual([
            body,
            { schedule: {}, version: 'v1' },
        ]);
        seen = [];
        for (const bad of [
            { schedule: {} },
            { version: 'v1' },
            { schedule: {}, version: 1 },
            { schedule: { fetch: {} }, version: 'v1' },
            { schedule: {}, version: 'v1', more: 1 },
            JSON.parse('{"schedule": {"__proto__": {}}, "version": "v1"}'),
        ])
            await expect(worker.setSchedule(bad)).rejects.toMatchObject({ status: 400 });
        expect(seen).toEqual([]);
    });

    test.each(['changed', 'read_only', 'bad_settings'])('says why: %s', async (error) => {
        answer = () => Response.json({ error }, { status: 409 });
        await expect(worker.setSchedule({})).rejects.toMatchObject({ status: 409, message: error });
    });

    test('says that a schedule was not saved', async () => {
        answer = () => Response.json({ error: 'not_saved' }, { status: 409 });
        await expect(worker.setSchedule({})).rejects.toMatchObject({
            status: 409,
            message: 'not_saved',
        });
    });

    test('gets the chosen chats, and never an empty choice', async () => {
        answer = () => Response.json({ ok: true }, { status: 202 });
        await worker.start({ action: 'fetch', kinds: ['photo'], chats: [5, -7] });
        expect(seen.map(({ body }) => body)).toEqual([
            '{"action":"fetch","kinds":["photo"],"chats":[5,-7]}',
        ]);
        seen = [];
        for (const chats of [
            [],
            null,
            5,
            ['5'],
            [1.5],
            [true],
            Array<number>(2001).fill(1),
            [2 ** 53],
        ]) {
            const job = { action: 'fetch', chats };
            await expect(worker.start(job)).rejects.toMatchObject({ status: 400 });
            await expect(worker.plan(job)).rejects.toMatchObject({ status: 400 });
        }
        const other = { action: 'verify', chats: [5] };
        await expect(worker.start(other)).rejects.toMatchObject({ status: 400 });
        expect(seen).toEqual([]);
    });

    test('estimates a download', async () => {
        answer = () => Response.json({ files: 252, seconds: 378, later: 1 });
        expect(await worker.plan({ action: 'retry', chats: [5] })).toEqual({
            files: 252,
            seconds: 378,
        });
        expect(seen).toEqual([
            { method: 'POST', path: '/plan', body: '{"action":"retry","chats":[5]}' },
        ]);
        await expect(worker.plan({ action: 'verify' })).rejects.toMatchObject({ status: 400 });
        answer = () => Response.json({ error: 'plan_failed' }, { status: 409 });
        await expect(worker.plan({ action: 'fetch' })).rejects.toMatchObject({
            status: 409,
            message: 'plan_failed',
        });
    });

    test('makes one estimate at a time, also if the visitor has left', async () => {
        const { promise: released, resolve: release } = Promise.withResolvers<null>();
        answer = () => released.then(() => Response.json({ files: 1, seconds: 1 }));
        const patient = new WorkerClient(socket, 100); // the limit of the other requests
        const first = patient.plan({ action: 'fetch' });
        await Bun.sleep(300);
        await expect(patient.plan({ action: 'fetch' })).rejects.toMatchObject({
            status: 409,
            message: 'plan_busy',
        });
        expect(seen).toHaveLength(1);
        release(null);
        expect(await first).toEqual({ files: 1, seconds: 1 });
        expect(await patient.plan({ action: 'fetch' })).toEqual({ files: 1, seconds: 1 });
    });

    test('says that an estimate takes too long', async () => {
        answer = () => Bun.sleep(1000).then(() => Response.json({ files: 1, seconds: 1 }));
        const quick = new WorkerClient(socket, 5000, 100);
        await expect(quick.plan({ action: 'fetch' })).rejects.toMatchObject({
            status: 409,
            message: 'plan_slow',
        });
        const away = new WorkerClient(join(root, 'none'));
        await expect(away.plan({ action: 'fetch' })).rejects.toMatchObject({ status: 502 });
    });

    test('gets an archive as a stream with its length', async () => {
        answer = () => Response.json({ ok: true }, { status: 202 });
        const body = () => new Blob(['PK', 'x'.repeat(10)]).stream();
        await worker.upload(body(), 12);
        expect(seen).toEqual([{ method: 'POST', path: '/upload', body: `PK${'x'.repeat(10)}` }]);
        for (const error of ['busy', 'not_zip', 'no_space', 'not_writable']) {
            answer = () => Response.json({ error }, { status: 409 });
            await expect(worker.upload(body(), 12)).rejects.toMatchObject({
                status: 409,
                message: error === 'busy' ? 'upload_busy' : error,
            });
        }
        answer = () => Response.json({ error: 'too_large' }, { status: 413 });
        await expect(worker.upload(body(), 12)).rejects.toMatchObject({
            status: 413,
            message: 'too_large',
        });
        answer = () => Response.json({ error: '/secret/path' }, { status: 409 });
        await expect(worker.upload(body(), 12)).rejects.toMatchObject({ status: 502 });
    });

    test('ends an upload when the visitor has left', async () => {
        const { promise: released, resolve: release } = Promise.withResolvers<null>();
        answer = () => released.then(() => Response.json({ ok: true }, { status: 202 }));
        const visitor = new AbortController();
        const upload = worker.upload(new Blob(['PK']).stream(), 2, visitor.signal);
        setTimeout(() => visitor.abort(), 50);
        setTimeout(() => release(null), 1000);
        await expect(upload).rejects.toMatchObject({ name: 'AbortError' });
    });

    test('may take longer for an archive than for other requests', async () => {
        answer = () => Bun.sleep(600).then(() => Response.json({ ok: true }, { status: 202 }));
        await worker.upload(new Blob(['PK']).stream(), 2);
    });

    test('stops only the job that is meant', async () => {
        answer = () => Response.json({ ok: true }, { status: 202 });
        await worker.stop({ id: 1798160000 });
        expect(seen.map(({ body }) => body)).toEqual(['{"id":1798160000}']);
        seen = [];
        for (const bad of [null, [], { id: '1' }, { id: 1.5 }, { job: 1 }])
            await expect(worker.stop(bad)).rejects.toMatchObject({ status: 400 });
        expect(seen).toEqual([]);
    });

    test('says why a job is not possible now', async () => {
        answer = () => Response.json({ error: 'busy' }, { status: 409 });
        await expect(worker.stop()).rejects.toMatchObject({ status: 409, message: 'busy' });
        answer = () => Response.json({ error: '/home/me/secret' }, { status: 409 });
        await expect(worker.stop()).rejects.toMatchObject({ status: 502 });
    });

    test('gets no list that is longer than there are types', async () => {
        const kinds = Array<string>(20).fill('photo');
        await expect(worker.start({ action: 'fetch', kinds })).rejects.toMatchObject({
            status: 400,
        });
        expect(seen).toEqual([]);
    });

    test('cannot fill the memory with its answer', async () => {
        let sent = 0;
        answer = () =>
            new Response(
                new ReadableStream({
                    pull(controller) {
                        if (sent > 50e6) return controller.close();
                        sent += 1e6;
                        controller.enqueue(new Uint8Array(1e6).fill(32));
                    },
                }),
            );
        const patient = new WorkerClient(socket, 20_000);
        await expect(patient.status()).rejects.toMatchObject({ status: 502 });
        expect(sent).toBeLessThan(20e6);
    });

    test('is not asked any longer if the visitor has left', async () => {
        answer = () => Bun.sleep(3000).then(() => Response.json(STATUS));
        const patient = new WorkerClient(socket, 20_000);
        const started = performance.now();
        const visitor = AbortSignal.timeout(100);
        await expect(patient.status(visitor)).rejects.toThrow();
        await expect(patient.runs(AbortSignal.abort())).rejects.toThrow();
        expect(performance.now() - started).toBeLessThan(2000);
    });

    test('has a time limit also if the visitor stays', async () => {
        answer = () => Bun.sleep(3000).then(() => Response.json(STATUS));
        const started = performance.now();
        const visitor = new AbortController();
        const quick = new WorkerClient(socket, 100);
        await expect(quick.status(visitor.signal)).rejects.toMatchObject({ status: 502 });
        expect(performance.now() - started).toBeLessThan(2000);
    });

    test('leaves a reason for the log, without the path', async () => {
        const away = new WorkerClient(join(root, 'none'));
        const error = await away.status().catch((e: unknown) => e);
        const text = JSON.stringify(describeError(error));
        expect(text).toMatch(/"cause":"\w+"/);
        expect(text).not.toContain(root);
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
