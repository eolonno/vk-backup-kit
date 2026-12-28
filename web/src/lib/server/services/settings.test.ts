import { afterAll, beforeEach, expect, test } from 'bun:test';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { WorkerClient } from './worker.ts';

const root = mkdtempSync(join(tmpdir(), 'vks-'));
const socket = join(root, 's');
let answer: () => Response;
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

const worker = new WorkerClient(socket, 300, 300);
const SETTING = {
    key: 'fetch.interval_s',
    value: 1,
    source: 'default',
    variable: null,
    hidden: false,
    editable: true,
};
const INFO = { settings: [SETTING], text: '[export]\n', version: 'v1', writable: true };

test('tells the settings', async () => {
    answer = () => Response.json({ ...INFO, later: 'unknown fields are left out' });
    expect(await worker.settings()).toEqual(INFO as never);
    expect(seen).toEqual([{ method: 'GET', path: '/settings', body: '' }]);
});

test('an older worker has no settings', async () => {
    answer = () => Response.json({ error: 'not_found' }, { status: 404 });
    expect(await worker.settings()).toBeNull();
});

test('saves values or the text', async () => {
    answer = () => Response.json({ ok: true, version: 'v2' });
    const values = {
        'fetch.interval_s': 2,
        'scope.include_chats': ['Fam*', 7],
        'scope.date_to': null,
    };
    expect(await worker.setSettings({ version: 'v1', values })).toBe('v2');
    expect(await worker.setSettings({ version: 'v1', text: '# x\n' })).toBe('v2');
    expect(seen.map(({ body }) => JSON.parse(body) as unknown)).toEqual([
        { version: 'v1', values },
        { version: 'v1', text: '# x\n' },
    ]);
});

test('sends nothing that is not a change of settings', async () => {
    for (const bad of [
        null,
        [],
        {},
        { version: 'v1' },
        { text: '' },
        { version: 1, text: '' },
        { version: 'v1', text: '', values: {} },
        { version: 'v1', text: 1 },
        { version: 'v1', values: { 'fetch.interval_s': { a: 1 } } },
        { version: 'v1', values: [], more: 1 },
    ])
        await expect(worker.setSettings(bad)).rejects.toMatchObject({ status: 400 });
    expect(seen).toEqual([]);
});

test('says why a setting was refused', async () => {
    const change = { version: 'v1', values: { 'storage.backend': 'x' } };
    for (const error of ['protected', 'locked', 'invalid']) {
        answer = () => Response.json({ error, detail: 'storage.backend' }, { status: 422 });
        await expect(worker.setSettings(change)).rejects.toMatchObject({
            status: 422,
            message: error,
            detail: 'storage.backend',
        });
    }
    answer = () => Response.json({ error: 'changed' }, { status: 409 });
    await expect(worker.setSettings(change)).rejects.toMatchObject({
        status: 409,
        message: 'changed',
    });
    answer = () => Response.json({ error: 'too_large' }, { status: 413 });
    await expect(worker.setSettings(change)).rejects.toMatchObject({
        status: 413,
        message: 'too_long',
    });
});
