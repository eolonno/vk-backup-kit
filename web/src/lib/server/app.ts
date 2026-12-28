import { Catalog } from './db/catalog.ts';
import { parseConfig, type Config } from './config/index.ts';
import { settingsStamp } from './config/settings.ts';
import { ConfigError } from './errors.ts';
import { Live } from './live.ts';
import { log, setLevel } from './log/index.ts';
import { MediaRepository } from './repositories/media.ts';
import { MessageRepository } from './repositories/messages.ts';
import { SearchRepository } from './repositories/search.ts';
import { SnapshotRepository } from './repositories/snapshot.ts';
import { ArchiveService } from './services/archive.ts';
import { ChatService } from './services/chats.ts';
import { MediaService } from './services/media.ts';
import { PeopleService } from './services/people.ts';
import { SearchService } from './services/search.ts';
import { SetupService } from './services/setup.ts';
import { WorkerClient } from './services/worker.ts';
import { createStorage, type Storage } from './storage/index.ts';
import { ThumbCache } from './thumbs/cache.ts';
import { Clock } from './time.ts';

/** Everything the routes and features share. Built once per process. */
export interface App {
    config: Config;
    clock: Clock;
    catalog: Catalog;
    storage: Storage;
    thumbs: ThumbCache;
    snapshots: SnapshotRepository;
    messages: MessageRepository;
    mediaList: MediaRepository;
    chats: ChatService;
    people: PeopleService;
    archive: ArchiveService;
    search: SearchService;
    media: MediaService;
    setup: SetupService;
    /** Null if the site runs without a worker that takes jobs. */
    worker: WorkerClient | null;
}

/** `present` is the app that this one replaces. */
export async function createApp(config: Config, present: App | null = null): Promise<App> {
    const clock = new Clock(config.timezone);
    const catalog = new Catalog(config.catalog);
    const storage = createStorage(config.storage);
    // Two caches for one folder would not count the files of each other.
    const thumbs =
        present?.config.cacheDir === config.cacheDir
            ? present.thumbs
            : await ThumbCache.open(config.cacheDir, config.thumbCacheBytes);
    thumbs.maxBytes = config.thumbCacheBytes;
    const dimensions = (sha256: string) => thumbs.dimensions(sha256);
    const snapshots = new SnapshotRepository(catalog, clock);
    const mediaList = new MediaRepository(catalog, clock, dimensions);
    const people = new PeopleService(snapshots, clock);
    return {
        config,
        clock,
        catalog,
        storage,
        thumbs,
        snapshots,
        messages: new MessageRepository(catalog, clock, dimensions),
        mediaList,
        chats: new ChatService(snapshots, clock),
        people,
        archive: new ArchiveService(catalog, snapshots, people, clock),
        search: new SearchService(new SearchRepository(clock), catalog, clock),
        media: new MediaService(mediaList, storage, thumbs, config),
        setup: new SetupService(catalog, config.statusFile),
        worker: config.workerSocket ? new WorkerClient(config.workerSocket) : null,
    };
}

/** The site reads `vkbackup.toml` again when it changes, so that nobody has to restart it. */
const live = new Live<Config, App>({
    stamp: () => settingsStamp(process.env),
    read: () => {
        const config = parseConfig(process.env);
        // An editor may replace the file in two steps. Without it, everything would be a default.
        if (started && (config.settings === 'missing' || config.settings === 'empty'))
            throw new ConfigError('the file is missing or empty');
        return config;
    },
    build: async (config, present) => {
        const created = await createApp(config, present);
        setLevel(config.logLevel); // not before, or a mistake might not be logged
        if (started) log.info('the settings have changed', { timezone: config.timezone });
        started = true;
        // Reads the whole catalog ahead of the first visitor.
        if (created.setup.catalog() === 'ready')
            created.snapshots
                .get()
                .catch((error) => log.error('cannot read the catalog', { error }));
        return created;
    },
    refused: (error) =>
        log.warn('the changed settings are not used', { reason: (error as Error).message }),
});
/** Whether there has been an app. A missing file is fine only before that. */
let started = false;

export function getApp(): Promise<App> {
    return live.get();
}
