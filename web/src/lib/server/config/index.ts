import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { z } from 'zod';
import { ConfigError } from '../errors.ts';
import { LEVELS } from '../log/index.ts';
import { normalizeTimezone } from '../time.ts';

/** Compose files pass unset variables as empty strings. */
const unset = (value: unknown) => (value === '' ? undefined : value);
const text = z.preprocess(unset, z.string().optional());
const flag = (fallback: boolean) =>
    z.preprocess(
        unset,
        z
            .enum(['true', 'false', '1', '0', 'yes', 'no'])
            .optional()
            .transform((v) => (v === undefined ? fallback : ['true', '1', 'yes'].includes(v))),
    );

const schema = z
    .object({
        VKBACKUP_CATALOG: text.default('../state/catalog.sqlite'),
        VKBACKUP_STATUS_FILE: text,
        VKBACKUP_WORKER_SOCKET: text,
        VKBACKUP_STORAGE_BACKEND: z.preprocess(unset, z.enum(['local', 'rclone']).default('local')),
        VKBACKUP_LOCAL_ROOT: text,
        VKBACKUP_RCLONE_REMOTE: text,
        VKBACKUP_RCLONE_BIN: z.preprocess(unset, z.string().default('rclone')),
        VKBACKUP_CACHE_DIR: text,
        VKBACKUP_THUMB_CACHE_MB: z.preprocess(unset, z.coerce.number().int().min(1).default(500)),
        VKBACKUP_TIMEZONE: z.preprocess(
            unset,
            z
                .string()
                .default('UTC+03:00')
                .transform((value, ctx) => {
                    const zone = normalizeTimezone(value);
                    if (zone) return zone;
                    ctx.addIssue("unknown time zone; use e.g. 'UTC+03:00' or 'Europe/Berlin'");
                    return z.NEVER;
                }),
        ),
        VKBACKUP_PREFER_ENRICHED: flag(true),
        VKBACKUP_VIEWER_ALLOWED_HOSTS: text.transform((value) =>
            (value ?? '')
                .split(',')
                .map((name) => name.trim().replace(/\.$/, '').toLowerCase())
                .filter(Boolean),
        ),
        VKBACKUP_VIEWER_USER: text,
        VKBACKUP_VIEWER_PASSWORD: text,
        LOG_LEVEL: z.preprocess(
            (v) => (typeof v === 'string' && v ? v.toLowerCase() : undefined),
            z.enum(LEVELS).default('info'),
        ),
    })
    .superRefine((env, ctx) => {
        const need = (key: string, message: string) =>
            ctx.addIssue({ code: 'custom', path: [key], message });
        if (env.VKBACKUP_STORAGE_BACKEND === 'local' && !env.VKBACKUP_LOCAL_ROOT)
            need('VKBACKUP_LOCAL_ROOT', 'required with the local backend');
        if (env.VKBACKUP_STORAGE_BACKEND === 'rclone') {
            if (!env.VKBACKUP_RCLONE_REMOTE)
                need('VKBACKUP_RCLONE_REMOTE', 'required with the rclone backend');
            else if (!/^[^-].*:|^\//.test(env.VKBACKUP_RCLONE_REMOTE))
                need('VKBACKUP_RCLONE_REMOTE', "expected 'name:path', e.g. 'nextcloud:VK'");
        }
        if (env.VKBACKUP_VIEWER_ALLOWED_HOSTS.some((name) => /[\s:/]/.test(name)))
            need(
                'VKBACKUP_VIEWER_ALLOWED_HOSTS',
                'names such as vk.example.org, without https:// and port',
            );
        if (!env.VKBACKUP_VIEWER_USER !== !env.VKBACKUP_VIEWER_PASSWORD)
            need('VKBACKUP_VIEWER_USER', 'set both the user and the password, or neither');
    });

export type StorageConfig =
    { backend: 'local'; root: string } | { backend: 'rclone'; remote: string; binary: string };

export interface Config {
    catalog: string;
    /** Written by `vkbackup worker`, if there is one. */
    statusFile: string | null;
    /** Where the worker takes jobs. They also need a login. */
    workerSocket: string | null;
    storage: StorageConfig;
    cacheDir: string;
    thumbCacheBytes: number;
    timezone: string;
    preferEnriched: boolean;
    /** Names under which the site may be opened, next to IP addresses and local names. */
    allowedHosts: string[];
    login: { user: string; password: string } | null;
    logLevel: (typeof LEVELS)[number];
}

/** Reads the settings from the environment. Messages name the variable but never its value. */
export function parseConfig(env: Record<string, string | undefined>): Config {
    const result = schema.safeParse(env);
    if (!result.success) {
        const problems = result.error.issues.map((i) => `${i.path.join('.')}: ${i.message}`);
        throw new ConfigError(`invalid settings\n  ${problems.join('\n  ')}`);
    }
    const v = result.data;
    return {
        catalog: v.VKBACKUP_CATALOG,
        statusFile: v.VKBACKUP_STATUS_FILE ?? null,
        workerSocket: v.VKBACKUP_WORKER_SOCKET ?? null,
        storage:
            v.VKBACKUP_STORAGE_BACKEND === 'local'
                ? { backend: 'local', root: v.VKBACKUP_LOCAL_ROOT! }
                : {
                      backend: 'rclone',
                      remote: v.VKBACKUP_RCLONE_REMOTE!,
                      binary: v.VKBACKUP_RCLONE_BIN,
                  },
        cacheDir: v.VKBACKUP_CACHE_DIR ?? join(tmpdir(), 'vk-backup-web'),
        thumbCacheBytes: v.VKBACKUP_THUMB_CACHE_MB * 2 ** 20,
        timezone: v.VKBACKUP_TIMEZONE,
        preferEnriched: v.VKBACKUP_PREFER_ENRICHED,
        allowedHosts: v.VKBACKUP_VIEWER_ALLOWED_HOSTS,
        login:
            v.VKBACKUP_VIEWER_USER && v.VKBACKUP_VIEWER_PASSWORD
                ? { user: v.VKBACKUP_VIEWER_USER, password: v.VKBACKUP_VIEWER_PASSWORD }
                : null,
        logLevel: v.LOG_LEVEL,
    };
}
