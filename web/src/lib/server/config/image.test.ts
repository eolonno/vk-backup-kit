import { expect, test } from 'bun:test';
import { join } from 'node:path';
import { parseConfig } from './index.ts';

const VKBACKUP_CONFIG = join(import.meta.dir, '../../../../docker/container.toml');

test('the image has its places in a file, so that variables with the new names count', () => {
    expect(parseConfig({ VKBACKUP_CONFIG })).toMatchObject({
        catalog: '/data/catalog.sqlite',
        storage: { backend: 'local', root: '/backup' },
        cacheDir: '/cache/web',
        timezone: '+03:00',
    });
    const env = {
        VKBACKUP_CONFIG,
        VKBACKUP_PUBLISH_PATH: '/p.sqlite',
        VKBACKUP_STORAGE_PATH: '/b',
        VKBACKUP_VIEWER_CACHE_DIR: '/c',
    };
    expect(parseConfig(env)).toMatchObject({
        catalog: '/p.sqlite',
        storage: { root: '/b' },
        cacheDir: '/c',
    });
});
