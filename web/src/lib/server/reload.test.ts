import { afterAll, beforeAll, expect, test } from 'bun:test';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { getApp } from './app.ts';
import { setLevel } from './log/index.ts';

/** The one app of the process, with a settings file that changes. */
const root = mkdtempSync(join(tmpdir(), 'vkr-'));
const file = join(root, 'vkbackup.toml');
const before = { ...process.env };
const write = (more: string) =>
    writeFileSync(
        file,
        `[storage.options]\npath = "backup"\n[viewer]\ncache_dir = "cache"\n${more}`,
    );

beforeAll(() => {
    for (const name of Object.keys(process.env))
        if (/^(?:VKBACKUP_|LOG_LEVEL$)/.test(name)) Reflect.deleteProperty(process.env, name);
    process.env.VKBACKUP_CONFIG = file;
    // As in Docker: with paths from variables, an empty file would be valid.
    process.env.VKBACKUP_STORAGE_PATH = join(root, 'backup');
    mkdirSync(join(root, 'backup'));
});
afterAll(() => {
    for (const name of Object.keys(process.env))
        if (!(name in before)) Reflect.deleteProperty(process.env, name);
    Object.assign(process.env, before);
    setLevel('info');
    rmSync(root, { recursive: true, force: true });
});

test('a changed file counts at once, and the cache of thumbnails stays the same', async () => {
    write('timezone = "UTC"\n');
    const first = await getApp();
    write('timezone = "Europe/Berlin"\n');
    const second = await getApp();
    expect(second.config.timezone).toBe('Europe/Berlin');
    expect(second.thumbs).toBe(first.thumbs);
});

test('an empty or missing file changes nothing while the site runs', async () => {
    const present = await getApp();
    writeFileSync(file, '');
    expect(await getApp()).toBe(present);
    rmSync(file);
    expect(await getApp()).toBe(present);
    write('timezone = "UTC"\n');
    expect((await getApp()).config.timezone).toBe('UTC');
});
