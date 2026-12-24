import { afterAll, beforeAll, describe, expect, test } from 'bun:test';
import { mkdtempSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { buildFixture, type Fixture } from '../../../../tests/fixture/build.ts';
import { createApp, type App } from '../app.ts';
import { parseConfig } from '../config/index.ts';

const root = mkdtempSync(join(tmpdir(), 'vkweb-setup-'));
const catalog = join(root, 'published', 'catalog.sqlite');
const statusFile = join(root, 'status.json');
let fixture: Fixture;
let app: App;

const NOW = Date.parse('2024-01-01T12:00:00Z');
function status(state: string, more: object = {}) {
    writeFileSync(
        statusFile,
        JSON.stringify({
            version: 1,
            state,
            error: null,
            updated_at: '2024-01-01T11:59:50+00:00',
            progress: null,
            ...more,
        }),
    );
    return app.setup.info(NOW).worker;
}

beforeAll(async () => {
    fixture = await buildFixture(join(root, 'data'));
    app = await createApp(
        parseConfig({
            VKBACKUP_CATALOG: catalog,
            VKBACKUP_STATUS_FILE: statusFile,
            VKBACKUP_LOCAL_ROOT: fixture.storage,
            VKBACKUP_CACHE_DIR: join(root, 'cache'),
            LOG_LEVEL: 'silent',
        }),
    );
});
afterAll(() => {
    app.catalog.close();
    rmSync(root, { recursive: true, force: true });
});

describe('before the first import', () => {
    test('the app starts, and says that the catalog is missing', () => {
        expect(app.setup.info(NOW)).toEqual({
            catalog: 'missing',
            worker: { state: 'silent', progress: null },
        });
    });

    test('shows what the worker does', () => {
        expect(status('waiting')).toEqual({ state: 'waiting', progress: null });
        expect(status('importing', { progress: { done: 1, total: 4 } })).toEqual({
            state: 'importing',
            progress: 0.25,
        });
        expect(status('importing', { progress: { done: 0, total: 0 } })?.progress).toBeNull();
        expect(status('something new')?.state).toBe('busy');
    });

    test('notices a worker that stopped, and a file it cannot read', () => {
        expect(status('importing', { updated_at: '2024-01-01T11:50:00+00:00' })?.state).toBe(
            'silent',
        );
        expect(status('importing', { updated_at: 'soon' })?.state).toBe('silent');
        expect(status('waiting', { version: 2 })?.state).toBe('silent');
        writeFileSync(statusFile, '{"version": 1');
        expect(app.setup.info(NOW).worker?.state).toBe('silent');
    });
});

describe('when the catalog appears', () => {
    test('a broken one is reported and not used', async () => {
        await Bun.write(catalog, 'not a database');
        expect(app.setup.catalog()).toBe('broken');
    });

    test('a good one is used without a restart', async () => {
        renameSync(fixture.catalog, catalog);
        expect(app.setup.catalog()).toBe('ready');
        expect(await app.chats.list()).toHaveLength(5);
    });
});
