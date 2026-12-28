import { chatOverview } from './chat-overview/index.ts';
import { coverage } from './coverage/index.ts';
import { overview } from './overview/index.ts';
import type { Feature, FeatureScope } from './types.ts';

/**
 * All statistics pages, in the order of the navigation. To add one, create a folder next to
 * this file and add a line here. The first of each scope opens by default.
 */
export const features: readonly Feature[] = [overview, coverage, chatOverview];

export function featuresOf(scope: FeatureScope): Feature[] {
    return features.filter((feature) => feature.scope === scope);
}

/** Without an id, the first feature of the scope. */
export function findFeature(scope: FeatureScope, id?: string): Feature | undefined {
    const all = featuresOf(scope);
    return id === undefined ? all[0] : all.find((feature) => feature.id === id);
}

/** The first feature of a scope has the short address. */
export function featureHref(base: `/${string}`, feature: Feature): `/${string}` {
    return featuresOf(feature.scope)[0] === feature ? base : `${base}/${feature.id}`;
}
