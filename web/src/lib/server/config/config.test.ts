import { afterAll, describe, expect, test } from 'bun:test';
import { chmodSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { join, relative } from 'node:path';
import { parseConfig } from './index.ts';
import { settingsStamp } from './settings.ts';

const root = mkdtempSync(join(tmpdir(), 'vkweb-config-'));
afterAll(() => rmSync(root, { recursive: true, force: true }));
const path = join(root, 'vkbackup.toml');

function read(text: string, env: Record<string, string> = {}) {
    writeFileSync(path, text);
    return parseConfig({ VKBACKUP_CONFIG: path, ...env });
}
const LOCAL = '[storage.options]\npath = "backup"\n';

describe('the settings file', () => {
    test('has everything the site needs, with paths next to the file', () => {
        const config = read(`
            [export]
            timezone = "Europe/Berlin"
            [state]
            dir = "my-state"
            [storage]
            options = { path = "backup" }
            [viewer]
            cache_dir = "~/thumbs"
            thumb_cache_mb = 7
            prefer_enriched = false
            allowed_hosts = ["NAS.local."]
            [worker]
            status_file = "/run/status.json"
            socket = "worker.sock"
            [logging]
            level = "WARNING"
        `);
        expect(config).toEqual({
            settings: 'file',
            catalog: join(root, 'my-state/catalog.sqlite'),
            statusFile: '/run/status.json',
            workerSocket: join(root, 'worker.sock'),
            storage: { backend: 'local', root: join(root, 'backup') },
            cacheDir: join(homedir(), 'thumbs'),
            thumbCacheBytes: 7 * 2 ** 20,
            timezone: 'Europe/Berlin',
            preferEnriched: false,
            allowedHosts: ['nas.local'],
            logLevel: 'warn',
        });
    });

    test('uses the published catalog, or the one in the default state folder', () => {
        expect(read(`${LOCAL}[publish]\npath = "p.sqlite"\n`).catalog).toBe(join(root, 'p.sqlite'));
        expect(read(LOCAL).catalog).toBe(join(root, 'state/catalog.sqlite'));
        expect(read(LOCAL, { VKBACKUP_STATE_DIR: '/data' }).catalog).toBe('/data/catalog.sqlite');
        expect(read(LOCAL, { VKBACKUP_PUBLISH_PATH: '/p' }).catalog).toBe('/p');
        expect(read(LOCAL, { VKBACKUP_CATALOG: '/c' }).catalog).toBe('/c');
    });

    test('sets up rclone as the command line does', () => {
        const text = `[storage]
            backend = "rclone"
            options = { remote = "nc:VK", binary = "/opt/rclone", config = "r.conf", extra_args = ["--bwlimit", "2M"] }`;
        expect(read(text).storage).toEqual({
            backend: 'rclone',
            remote: 'nc:VK',
            binary: '/opt/rclone',
            configFile: join(root, 'r.conf'),
            extraArgs: ['--bwlimit', '2M'],
        });
        expect(
            read(text, {
                VKBACKUP_RCLONE_REMOTE: 'b:',
                VKBACKUP_RCLONE_CONFIG: '/r.conf',
                VKBACKUP_RCLONE_BIN: 'rc',
            }).storage,
        ).toMatchObject({ remote: 'b:', configFile: '/r.conf', binary: 'rc' });
    });

    test('options in the file do not count for another backend', () => {
        const rclone = '[storage]\nbackend = "rclone"\noptions = { remote = "nc:VK" }\n';
        const local = { VKBACKUP_STORAGE_BACKEND: 'local' };
        expect(() => read(rclone, local)).toThrow('storage.options.path');
        expect(read(rclone, { ...local, VKBACKUP_STORAGE_PATH: '/b' }).storage).toEqual({
            backend: 'local',
            root: '/b',
        });
        const env = { VKBACKUP_STORAGE_BACKEND: 'rclone', VKBACKUP_RCLONE_REMOTE: 'x:' };
        expect(read('[storage.options]\nbinary = "evil"\n', env).storage).toMatchObject({
            binary: 'rclone',
        });
    });

    test('variables win, also under their old names', () => {
        const text = `${LOCAL}[viewer]\nthumb_cache_mb = 1\nprefer_enriched = true\ncache_dir = "c"\n`;
        const mb = 2 ** 20;
        expect(read(text, { VKBACKUP_VIEWER_THUMB_CACHE_MB: '2' }).thumbCacheBytes).toBe(2 * mb);
        expect(read(text, { VKBACKUP_THUMB_CACHE_MB: '3' }).thumbCacheBytes).toBe(3 * mb);
        expect(read(text, { VKBACKUP_VIEWER_PREFER_ENRICHED: 'false' }).preferEnriched).toBe(false);
        expect(read(text, { VKBACKUP_PREFER_ENRICHED: 'no' }).preferEnriched).toBe(false);
        expect(read(text, { VKBACKUP_VIEWER_CACHE_DIR: '/a' }).cacheDir).toBe('/a');
        expect(read(text, { VKBACKUP_LOCAL_ROOT: '/r' }).storage).toMatchObject({ root: '/r' });
        expect(read(text, { VKBACKUP_LOG_LEVEL: 'ERROR' }).logLevel).toBe('error');
        // compose.yaml sets both, and the thumbnails must stay where they are
        const both = { VKBACKUP_VIEWER_CACHE_DIR: '/cache', VKBACKUP_CACHE_DIR: '/cache/web' };
        expect(read(text, both).cacheDir).toBe('/cache/web');
        expect(read(text, { VKBACKUP_VIEWER_THUMB_CACHE_MB: '' }).thumbCacheBytes).toBe(mb);
    });

    test('shows times in the zone of the viewer, else in the one of the archive', () => {
        const zone = (text: string, env = {}) => read(LOCAL + text, env).timezone;
        const both = '[export]\ntimezone = "UTC"\n[viewer]\ntimezone = "+05:00"\n';
        expect(zone('')).toBe('+03:00');
        expect(zone('[export]\ntimezone = "UTC"\n')).toBe('UTC');
        expect(zone(both)).toBe('+05:00');
        expect(zone(both, { VKBACKUP_TIMEZONE: '+1' })).toBe('+05:00');
        expect(zone(both, { VKBACKUP_VIEWER_TIMEZONE: '+2' })).toBe('+02:00');
        expect(zone('[viewer]\ntimezone = ""\n[export]\ntimezone = "UTC"\n')).toBe('UTC');
    });

    test('does not look for copies in a storage that the site cannot reach', () => {
        const text = `${LOCAL}[enriched]\nbackend = "local"\noptions = { path = "/photos" }\n`;
        expect(read(text).preferEnriched).toBe(false);
    });

    test('every older name wins over the new one', () => {
        const env = {
            VKBACKUP_LOCAL_ROOT: '/old',
            VKBACKUP_STORAGE_PATH: '/new',
            VKBACKUP_THUMB_CACHE_MB: '3',
            VKBACKUP_VIEWER_THUMB_CACHE_MB: '4',
            VKBACKUP_PREFER_ENRICHED: 'false',
            VKBACKUP_VIEWER_PREFER_ENRICHED: 'true',
            LOG_LEVEL: 'error',
            VKBACKUP_LOG_LEVEL: 'debug',
            VKBACKUP_CATALOG: '/old.sqlite',
            VKBACKUP_PUBLISH_PATH: '/new.sqlite',
        };
        expect(read('', env)).toMatchObject({
            storage: { root: '/old' },
            thumbCacheBytes: 3 * 2 ** 20,
            preferEnriched: false,
            logLevel: 'error',
            catalog: '/old.sqlite',
        });
    });

    test('variables may have capital letters and start at the home folder', () => {
        for (const [value, wanted] of [
            ['True', true],
            ['FALSE', false],
        ] as const)
            expect(read(LOCAL, { VKBACKUP_VIEWER_PREFER_ENRICHED: value }).preferEnriched).toBe(
                wanted,
            );
        const config = read(LOCAL, {
            VKBACKUP_VIEWER_CACHE_DIR: '~/e',
            VKBACKUP_STATUS_FILE: 's.json', // from the current folder, not from the one of the file
            VKBACKUP_WORKER_SOCKET: '~/w.sock',
        });
        expect(config.cacheDir).toBe(join(homedir(), 'e'));
        expect(config.statusFile).toBe('s.json');
        expect(config.workerSocket).toBe(join(homedir(), 'w.sock'));
    });

    test('a missing file is named if something is missing', () => {
        const env = { VKBACKUP_CONFIG: join(root, 'typo.toml') };
        expect(() => parseConfig(env)).toThrow('VKBACKUP_CONFIG: there is no such file');
        expect(() => parseConfig({ VKBACKUP_CONFIG: `~/${crypto.randomUUID()}/x.toml` })).toThrow(
            'there is no such file',
        );
    });

    test('a missing file is named only if it is missing', () => {
        expect(() => parseConfig({})).not.toThrow('VKBACKUP_CONFIG:');
        expect(() => read('')).toThrow('storage.options.path');
        expect(() => read('')).not.toThrow('no such file');
    });

    test('the path of the file may start at the home folder', () => {
        writeFileSync(path, LOCAL);
        const fromHome = `~/${relative(homedir(), path)}`;
        expect(parseConfig({ VKBACKUP_CONFIG: fromHome }).settings).toBe('file');
    });

    test('names of the language itself are not settings', () => {
        expect(() => read('[__proto__.storage.options]\npath = "/x"\n')).toThrow(
            'storage.options.path',
        );
    });

    test('is optional', () => {
        const env = { VKBACKUP_LOCAL_ROOT: '/backup' };
        expect(parseConfig(env)).toMatchObject({
            settings: 'none',
            catalog: '../state/catalog.sqlite',
        });
        const missing = { ...env, VKBACKUP_CONFIG: join(root, 'missing.toml') };
        expect(parseConfig(missing).settings).toBe('missing'); // as in the older compose.yaml
    });

    test('names what is wrong, but never a value', () => {
        const rclone = '[storage]\nbackend = "rclone"\n';
        for (const [text, message] of [
            [`${LOCAL}[viewer]\nthumb_cache_mb = "hunter2"\n`, 'viewer.thumb_cache_mb'],
            [`${LOCAL}[viewer]\nthumb_cache_mb = 0\n`, 'viewer.thumb_cache_mb'],
            [`${LOCAL}[viewer]\nprefer_enriched = "hunter2"\n`, 'viewer.prefer_enriched'],
            [`${LOCAL}[viewer]\nallowed_hosts = "hunter2"\n`, 'viewer.allowed_hosts'],
            [`${LOCAL}[viewer]\nallowed_hosts = ["https://hunter2"]\n`, 'viewer.allowed_hosts'],
            [`${LOCAL}[viewer]\ntimezone = "hunter2"\n`, 'viewer.timezone'],
            [`${LOCAL}[viewer]\nbasic_auth_password = "hunter2"\n`, 'the login was removed'],
            [`${LOCAL}[logging]\nlevel = "hunter2"\n`, 'logging.level'],
            ['viewer = "hunter2"\n', 'viewer: expected a table'],
            ['[storage]\noptions = "hunter2"\n', 'storage.options: expected a table'],
            ['[storage]\nbackend = "hunter2"\n', 'storage.backend'],
            ['[storage.options]\npath = ["hunter2"]\n', 'storage.options.path'],
            [`${rclone}options = { remote = "hunter2" }\n`, 'storage.options.remote'],
            [`${rclone}options = { remote = "x:", extra_args = "hunter2" }\n`, 'extra_args'],
            ['pass = hunter2\n', 'not valid TOML'],
            ['"hunter2" = 1\n"hunter2" = 2\n', 'not valid TOML'],
        ] as const) {
            expect(() => read(text), text).toThrow(message);
            expect(() => read(text), text).not.toThrow('hunter2');
        }
    });

    test('a file that cannot be read is an error', () => {
        expect(() => parseConfig({ VKBACKUP_CONFIG: root })).toThrow('VKBACKUP_CONFIG');
        writeFileSync(path, LOCAL);
        chmodSync(path, 0o000);
        try {
            if (process.getuid?.() !== 0)
                expect(() => parseConfig({ VKBACKUP_CONFIG: path })).toThrow('VKBACKUP_CONFIG');
        } finally {
            chmodSync(path, 0o600);
        }
    });

    test('reads our own files', async () => {
        const repo = join(import.meta.dir, '../../../../..');
        const files = [...new Bun.Glob('examples/*.toml').scanSync(repo)];
        expect(files.length).toBeGreaterThan(2);
        for (const file of [...files, 'src/vkbackup/config_template.toml'])
            expect(parseConfig({ VKBACKUP_CONFIG: join(repo, file) }).settings, file).toBe('file');
    });
});

test('an empty settings file is told apart, because an editor may be writing it', () => {
    const folder = mkdtempSync(join(tmpdir(), 'vkc-'));
    const file = join(folder, 'vkbackup.toml');
    const env = { VKBACKUP_CONFIG: file, VKBACKUP_STORAGE_PATH: '/x' };
    writeFileSync(file, '\n');
    expect(parseConfig(env).settings).toBe('empty');
    writeFileSync(file, '[export]\n');
    expect(parseConfig(env).settings).toBe('file');
    rmSync(folder, { recursive: true });
});

test('the stamp of the settings file changes with its permissions', async () => {
    const folder = mkdtempSync(join(tmpdir(), 'vkc-'));
    const file = join(folder, 'vkbackup.toml');
    writeFileSync(file, '# x\n');
    const before = settingsStamp({ VKBACKUP_CONFIG: file });
    await Bun.sleep(20);
    chmodSync(file, 0o600);
    chmodSync(file, 0o640);
    expect(settingsStamp({ VKBACKUP_CONFIG: file })).not.toBe(before);
    rmSync(folder, { recursive: true });
});
