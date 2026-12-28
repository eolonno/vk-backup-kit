import type { Component } from 'svelte';

/** `archive` features are pages under `/stats`, `chat` features under `/chats/[id]/stats`. */
export type FeatureScope = 'archive' | 'chat';

export interface Feature<Data = unknown> {
    /** The folder name and the last part of the address. */
    id: string;
    scope: FeatureScope;
    /** A function, because the language depends on the request. */
    title: () => string;
    /** Loaded on demand, so that charts do not slow down the chats. */
    page: () => Promise<{ default: Component<{ data: Data }> }>;
}

export function defineFeature<Data>(feature: Feature<Data>): Feature {
    return feature as unknown as Feature;
}
