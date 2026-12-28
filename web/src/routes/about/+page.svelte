<script lang="ts">
    import TriangleAlert from '@lucide/svelte/icons/triangle-alert';
    import Section from '#lib/components/charts/Section.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { bytes, longDate, shortDate, t, zoneName } from '#lib/i18n/index.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();

    /** Translates the result, and leaves the reason as vkbackup wrote it. */
    function result(status: string): string {
        const [, state = '', reason = ''] = /^([^:]*)(.*)$/s.exec(status) ?? [];
        return Object.hasOwn(t.about.states, state) ? t.about.states[state] + reason : status;
    }
</script>

<svelte:head><title>{t.about.title}</title></svelte:head>

{#snippet facts(rows: [label: string, value: string][])}
    <dl class="divide-y text-sm">
        {#each rows as [label, value] (label)}
            <div class="grid grid-cols-[9rem_1fr] gap-3 py-2 sm:grid-cols-[12rem_1fr]">
                <dt class="text-muted-foreground">{label}</dt>
                <dd class="wrap-anywhere">{value}</dd>
            </div>
        {/each}
    </dl>
{/snippet}

<PageHeader><h1 class="font-semibold">{t.about.title}</h1></PageHeader>
<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto">
    <div class="page-body py-6 md:py-8">
        <p class="mb-8 flex items-start gap-3 rounded-xl border bg-card p-4 text-sm">
            <TriangleAlert class="mt-0.5 size-4.5 shrink-0 text-lost" />
            <span class="max-w-prose">{t.about.privacy}</span>
        </p>
        <div class="grid grid-cols-1 items-start gap-x-12 gap-y-10 @4xl:grid-cols-2">
            <Section title={t.about.catalog}>
                {@render facts([
                    [t.about.updated, `${longDate(data.catalog.date)}, ${data.catalog.time}`],
                    [t.about.size, bytes(data.catalog.size)],
                    [t.about.schema, String(data.catalog.schema)],
                    [t.about.texts, data.info.hasText ? t.about.textsOn : t.about.textsOff],
                ])}
            </Section>
            <Section title={t.about.viewer}>
                {@render facts([
                    [t.about.version, data.info.version],
                    [
                        t.about.backend,
                        data.storage === 'local folder' ? t.about.localFolder : data.storage,
                    ],
                    [
                        t.about.cache,
                        t.about.cacheUse(
                            data.cache.files,
                            bytes(data.cache.bytes),
                            bytes(data.cache.maxBytes),
                        ),
                    ],
                    [t.about.timezone, zoneName(data.info.timezone)],
                ])}
            </Section>
            <Section title={t.about.runs} class="@4xl:col-span-2">
                {#if data.runs.length}
                    <table class="w-full max-w-3xl text-sm">
                        <thead class="text-left text-xs text-muted-foreground">
                            <tr>
                                <th class="pb-1 font-medium">{t.about.command}</th>
                                <th class="pb-1 font-medium">{t.about.started}</th>
                                <th class="pb-1 font-medium">{t.about.status}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each data.runs as run (run.id)}
                                <tr class="border-t">
                                    <td class="py-2 font-mono text-[0.92em]">{run.command}</td>
                                    <td class="py-2">
                                        {run.date ? shortDate(run.date) : ''}
                                        <span class="figures text-muted-foreground">
                                            {run.time}
                                        </span>
                                    </td>
                                    <td class="py-2">{result(run.status)}</td>
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                {:else}
                    <p class="text-muted-foreground">{t.about.noRuns}</p>
                {/if}
            </Section>
        </div>
    </div>
</div>
