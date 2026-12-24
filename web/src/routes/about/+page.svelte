<script lang="ts">
    import Section from '#lib/components/charts/Section.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { bytes, longDate, shortDate, t, zoneName } from '#lib/i18n/index.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();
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
    <div class="flex max-w-2xl flex-col gap-10 px-4 py-6 md:px-8 md:py-8">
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
                [t.about.backend, data.storage],
                [
                    t.about.cache,
                    t.about.cacheUse(
                        data.cache.files,
                        bytes(data.cache.bytes),
                        bytes(data.cache.maxBytes),
                    ),
                ],
                [t.about.timezone, zoneName(data.info.timezone)],
                [t.about.login, data.login ? t.about.loginOn : t.about.loginOff],
            ])}
            <p class="mt-3 text-sm text-muted-foreground">{t.about.privacy}</p>
        </Section>
        <Section title={t.about.runs}>
            {#if data.runs.length}
                <table class="w-full text-sm">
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
                                    <span class="figures text-muted-foreground">{run.time}</span>
                                </td>
                                <td class="py-2">{run.status}</td>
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
