import { afterAll, beforeAll, describe, expect, test } from 'bun:test';
import { Database } from 'bun:sqlite';
import { mkdtempSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { buildFixture, type Fixture } from '../../../../tests/fixture/build.ts';
import { createApp, type App } from '../app.ts';
import { parseConfig } from '../config/index.ts';
import { SetupService } from './setup.ts';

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
            worker: { state: 'silent', progress: null, badArchive: false, stopped: false },
        });
    });

    test('shows what the worker does', () => {
        expect(status('waiting')).toEqual({
            state: 'waiting',
            progress: null,
            badArchive: false,
            stopped: false,
        });
        expect(status('importing', { progress: { done: 1, total: 4 } })).toEqual({
            state: 'importing',
            progress: 0.25,
            badArchive: false,
            stopped: false,
        });
        expect(status('importing', { progress: { done: 0, total: 0 } })?.progress).toBeNull();
        expect(status('something new')?.state).toBe('busy');
    });

    test('tells a bad archive from a problem that passes', () => {
        expect(status('failed', { error: 'archive' })?.badArchive).toBe(true);
        expect(status('failed', { error: 'restore' })?.badArchive).toBe(false);
        expect(status('failed', { error: 'restore' })?.stopped).toBe(false);
        expect(status('failed', { error: 'stopped' })?.stopped).toBe(true);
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

    test('half of the first import is not shown', () => {
        rmSync(catalog);
        renameSync(fixture.catalog, catalog);
        const db = new Database(catalog);
        const runs = db.query("SELECT status FROM runs WHERE command = 'index'").values();
        db.run("UPDATE runs SET status = 'running' WHERE command = 'index'");
        db.run("INSERT INTO meta VALUES('import_running', '1')");
        expect(app.setup.catalog()).toBe('importing');
        expect(app.setup.waiting()).toBe(true);
        db.run("DELETE FROM meta WHERE key = 'import_running'");
        expect(app.setup.catalog()).toBe('ready');
        db.run("INSERT INTO meta VALUES('import_running', '1')");
        expect(app.setup.catalog()).toBe('ready'); // a later import hides nothing
        // Also for a site that starts only now, if an earlier import was completed.
        const restarted = new SetupService(app.catalog, null);
        expect(restarted.catalog()).toBe('importing');
        db.run(
            `INSERT INTO runs(run_id, command, started_at, status, params)
             VALUES('earlier', 'index', '2024-01-01', 'done', '{}')`,
        );
        expect(restarted.catalog()).toBe('ready');
        db.run("DELETE FROM runs WHERE run_id = 'earlier'");
        for (const [status] of runs)
            db.run("UPDATE runs SET status = ? WHERE command = 'index'", [status as string]);
        db.run("DELETE FROM meta WHERE key = 'import_running'");
        db.close();
        renameSync(catalog, fixture.catalog);
        expect(app.setup.catalog()).toBe('missing');
        expect(app.setup.waiting()).toBe(false); // it was there, so this is a problem
    });

    test('a good one is used without a restart', async () => {
        renameSync(fixture.catalog, catalog);
        expect(app.setup.catalog()).toBe('ready');
        expect(await app.chats.list()).toHaveLength(5);
    });
});
