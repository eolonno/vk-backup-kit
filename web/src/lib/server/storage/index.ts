import type { StorageConfig } from '../config/index.ts';
import { LocalStorage } from './local.ts';
import { RcloneStorage } from './rclone.ts';
import type { Storage } from './types.ts';

export type { Range, Storage } from './types.ts';

export function createStorage(config: StorageConfig): Storage {
    return config.backend === 'local' ? new LocalStorage(config.root) : new RcloneStorage(config);
}
