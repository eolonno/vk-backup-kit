import { resolve } from 'node:path';
import { buildFixture } from './build.ts';

/** `bun run fixture [folder]`: sample data to develop with, without a backup of your own. */
const root = resolve(process.argv[2] ?? 'sample.local');
const { catalog, storage } = await buildFixture(root);
console.log(`VKBACKUP_CATALOG=${catalog}\nVKBACKUP_LOCAL_ROOT=${storage}`);
