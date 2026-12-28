<!-- Draws one feature, and the links to the others of its scope. -->
<script lang="ts">
    import Tabs from '#lib/components/common/Tabs.svelte';
    import { t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import { featureHref, featuresOf, findFeature } from './registry.ts';
    import type { FeatureScope } from './types.ts';

    interface Props {
        scope: FeatureScope;
        /** Address of the first feature. */
        base: `/${string}`;
        id: string;
        data: unknown;
    }
    let { scope, base, id, data }: Props = $props();

    const all = $derived(featuresOf(scope));
    const feature = $derived(findFeature(scope, id));
</script>

{#if all.length > 1}
    <div class="scrollbar-slim overflow-x-auto border-b px-1 md:px-3 md:py-1">
        <Tabs
            label={t.stats.nav}
            items={all.map((item) => ({
                href: link(featureHref(base, item)),
                label: item.title(),
                active: item.id === id,
            }))}
        />
    </div>
{/if}
<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto" data-testid="feature-{id}">
    <!-- Outside of the await, or the page of the last feature would get the data of this one. -->
    {#key data}
        {#if feature}
            {#await feature.page() then { default: Page }}
                <div class="page-body py-6 md:py-8">
                    <div class="flex flex-col gap-10"><Page {data} /></div>
                </div>
            {:catch}
                <p class="p-6">{t.errors.server}</p>
            {/await}
        {/if}
    {/key}
</div>
