import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { ConfigError } from '../errors.ts';
import { LEVELS } from '../log/index.ts';
import { normalizeTimezone } from '../time.ts';
import { Settings, type Env } from './settings.ts';

export type StorageConfig =
    | { backend: 'local'; root: string }
    | {
          backend: 'rclone';
          remote: string;
          binary: string;
          /** Null for the one that rclone finds by itself. */
          configFile: string | null;
          extraArgs: string[];
      };

export interface Config {
    /** Whether `vkbackup.toml` was read. */
    settings: 'file' | 'empty' | 'missing' | 'none';
    catalog: string;
    /** Written by `vkbackup worker`, if there is one. */
    statusFile: string | null;
    /** Where the worker takes jobs. */
    workerSocket: string | null;
    storage: StorageConfig;
    cacheDir: string;
    thumbCacheBytes: number;
    timezone: string;
    preferEnriched: boolean;
    /** Names under which the site may be opened, next to IP addresses and local names. */
    allowedHosts: string[];
    logLevel: (typeof LEVELS)[number];
}

const LOGIN_REMOVED =
    'the login was removed; delete this setting, and keep the site in a private network';

/**
 * Reads `vkbackup.toml`, the file of the command line, and the environment, which wins. Messages
 * name the variable or the key, but never its value.
 *
 * Where a setting has two variables, the first is the old name that only this site knows.
 */
export function parseConfig(env: Env): Config {
    const s = new Settings(env);

    // Removed, but not ignored: an update must not open the site to everyone without a word.
    for (const [variable, key] of [
        ['VKBACKUP_VIEWER_USER', 'viewer.basic_auth_user'],
        ['VKBACKUP_VIEWER_PASSWORD', 'viewer.basic_auth_password'],
    ] as const) {
        const login = s.find([variable], key);
        if (login) s.problem(login.name, LOGIN_REMOVED);
    }

    const config: Config = {
        settings: s.state,
        catalog: catalog(s),
        statusFile: s.path(['VKBACKUP_STATUS_FILE'], 'worker.status_file'),
        workerSocket: s.path(['VKBACKUP_WORKER_SOCKET'], 'worker.socket'),
        storage: storage(s),
        cacheDir:
            s.path(['VKBACKUP_CACHE_DIR', 'VKBACKUP_VIEWER_CACHE_DIR'], 'viewer.cache_dir') ??
            join(tmpdir(), 'vk-backup-web'),
        thumbCacheBytes:
            (s.integer(
                ['VKBACKUP_THUMB_CACHE_MB', 'VKBACKUP_VIEWER_THUMB_CACHE_MB'],
                'viewer.thumb_cache_mb',
            ) ?? 500) *
            2 ** 20,
        timezone: timezone(s),
        preferEnriched:
            // Copies in a storage of their own are out of reach. Then the originals are shown.
            !s.find([], 'enriched.backend') &&
            (s.flag(
                ['VKBACKUP_PREFER_ENRICHED', 'VKBACKUP_VIEWER_PREFER_ENRICHED'],
                'viewer.prefer_enriched',
            ) ??
                true),
        allowedHosts: allowedHosts(s),
        logLevel: logLevel(s),
    };
    if (s.problems.length && s.state === 'missing')
        s.problem('VKBACKUP_CONFIG', 'there is no such file (it is optional)');
    if (s.problems.length) throw new ConfigError(`invalid settings\n  ${s.problems.join('\n  ')}`);
    return config;
}

/** The finished copy if there is one, else the catalog of the command line. */
function catalog(s: Settings): string {
    const file =
        s.path(['VKBACKUP_CATALOG'], null) ?? s.path(['VKBACKUP_PUBLISH_PATH'], 'publish.path');
    if (file) return file;
    const state = s.path(['VKBACKUP_STATE_DIR'], 'state.dir');
    if (state) return join(state, 'catalog.sqlite');
    return s.state === 'file' ? s.nextToFile('state/catalog.sqlite') : '../state/catalog.sqlite';
}

function storage(s: Settings): StorageConfig {
    const chosen = s.text(['VKBACKUP_STORAGE_BACKEND'], 'storage.backend') ?? 'local';
    // The options in the file belong to the backend in the file.
    if (chosen !== (s.text([], 'storage.backend') ?? 'local')) s.ignore('storage.options');
    if (chosen === 'local') {
        const root = s.path(
            ['VKBACKUP_LOCAL_ROOT', 'VKBACKUP_STORAGE_PATH'],
            'storage.options.path',
        );
        if (!root)
            s.problem(
                'VKBACKUP_STORAGE_PATH or storage.options.path',
                'required with the local backend',
            );
        return { backend: 'local', root: root ?? '' };
    }
    if (chosen !== 'rclone')
        s.problem(
            s.find(['VKBACKUP_STORAGE_BACKEND'], 'storage.backend')!.name,
            "the web app can only read 'local' and 'rclone'",
        );
    const remote = s.find(['VKBACKUP_RCLONE_REMOTE'], 'storage.options.remote');
    const value = s.text(['VKBACKUP_RCLONE_REMOTE'], 'storage.options.remote');
    if (chosen === 'rclone' && !remote)
        s.problem(
            'VKBACKUP_RCLONE_REMOTE or storage.options.remote',
            'required with the rclone backend',
        );
    else if (value !== null && !/^[^-].*:|^\//.test(value))
        s.problem(remote!.name, "expected 'name:path', e.g. 'nextcloud:VK'");
    return {
        backend: 'rclone',
        remote: value ?? '',
        binary: s.text(['VKBACKUP_RCLONE_BIN'], 'storage.options.binary') ?? 'rclone',
        configFile: s.path(['VKBACKUP_RCLONE_CONFIG'], 'storage.options.config'),
        extraArgs: s.list([], 'storage.options.extra_args') ?? [],
    };
}

/** As in Python: `viewer.timezone`, or the one of the archive. */
function timezone(s: Settings): string {
    for (const [variable, key] of [
        ['VKBACKUP_VIEWER_TIMEZONE', 'viewer.timezone'],
        ['VKBACKUP_TIMEZONE', 'export.timezone'],
    ] as const) {
        const value = s.text([variable], key);
        if (value === null) continue;
        const zone = normalizeTimezone(value);
        if (zone) return zone;
        s.problem(
            s.find([variable], key)!.name,
            "unknown time zone; use e.g. 'UTC+03:00' or 'Europe/Berlin'",
        );
        break;
    }
    return '+03:00';
}

function allowedHosts(s: Settings): string[] {
    const at = [['VKBACKUP_VIEWER_ALLOWED_HOSTS'], 'viewer.allowed_hosts'] as const;
    const names = (s.list(...at) ?? [])
        .map((name) => name.trim().replace(/\.$/, '').toLowerCase())
        .filter(Boolean);
    if (names.some((name) => /[\s:/]/.test(name)))
        s.problem(s.find(...at)!.name, 'names such as vk.example.org, without https:// and port');
    return names;
}

function logLevel(s: Settings): Config['logLevel'] {
    const at = [['LOG_LEVEL', 'VKBACKUP_LOG_LEVEL'], 'logging.level'] as const;
    const value = s.text(...at)?.toLowerCase();
    const level = LEVELS.find((l) => l === (value === 'warning' ? 'warn' : value));
    if (value && !level) s.problem(s.find(...at)!.name, `must be one of ${LEVELS.join(', ')}`);
    return level ?? 'info';
}
