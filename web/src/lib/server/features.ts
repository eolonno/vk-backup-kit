import { findFeature } from '#lib/features/registry.ts';
import type { FeatureScope } from '#lib/features/types.ts';
import { NotFound } from './errors.ts';
import type { App } from './app.ts';
import { memo, type ChatFacts, type Snapshot } from './repositories/snapshot.ts';

export interface FeatureContext {
    app: App;
    snapshot: Snapshot;
}

/** What a feature's `server.ts` exports as `load`. The result must be plain JSON data. */
export type ArchiveLoader<Data> = (context: FeatureContext) => Data | Promise<Data>;
export type ChatLoader<Data> = (context: FeatureContext, chat: ChatFacts) => Data | Promise<Data>;

type Module = { load: ArchiveLoader<unknown> & ChatLoader<unknown> };

/** Runs a feature. Results are kept until the catalog changes. */
export async function loadFeature(
    app: App,
    scope: FeatureScope,
    id: string | undefined,
    chatId?: number,
): Promise<{ id: string; data: unknown }> {
    const feature = findFeature(scope, id);
    if (!feature) throw new NotFound('no such statistics');
    const snapshot = await app.snapshots.get();
    // The id comes from the registry, never from the address.
    const { load } = (await import(`../features/${feature.id}/server.ts`)) as Module;
    if (scope === 'archive')
        return {
            id: feature.id,
            data: await memo(snapshot, `feature:${feature.id}`, () =>
                load({ app, snapshot }, null!),
            ),
        };
    const chat = snapshot.byId.get(chatId!);
    if (!chat) throw new NotFound('no such chat');
    return { id: feature.id, data: await load({ app, snapshot }, chat) };
}
