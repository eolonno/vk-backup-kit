<script lang="ts">
    import Section from '#lib/components/charts/Section.svelte';
    import Empty from '#lib/components/common/Empty.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { number, t } from '#lib/i18n/index.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();
    const overview = $derived(data.overview);
</script>

<svelte:head><title>{t.archive.title}</title></svelte:head>

<PageHeader><h1 class="font-semibold">{t.archive.title}</h1></PageHeader>
<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto">
    <div class="flex max-w-3xl flex-col gap-10 px-4 py-6 md:px-8 md:py-8">
        {#if overview.sections.length}
            <ul class="-mx-2 grid gap-x-8 sm:grid-cols-2" data-testid="sections">
                {#each overview.sections as section (section.id)}
                    <li>
                        <a
                            href="/archive/{section.id}{section.entries ? '' : '?old=1'}"
                            class="flex min-h-12 items-center gap-3 rounded-lg px-2 text-sm hover:bg-accent/60"
                        >
                            <span class="min-w-0 flex-1 truncate font-medium">
                                {t.archive.sections[section.id]}
                            </span>
                            <span class="figures text-muted-foreground">
                                {number(section.entries)}
                            </span>
                        </a>
                    </li>
                {/each}
            </ul>
        {:else}
            <Empty title={t.archive.empty} hint={t.archive.emptyHint} />
        {/if}
        {#if Object.keys(overview.files).length}
            <Section title={t.archive.files} hint={t.archive.filesHint}>
                <dl class="divide-y text-sm">
                    {#each Object.entries(overview.files) as [state, count] (state)}
                        <div class="flex justify-between gap-4 py-2">
                            <dt>
                                {Object.hasOwn(t.archive.states, state)
                                    ? t.archive.states[state]
                                    : state}
                            </dt>
                            <dd class="figures text-muted-foreground">{number(count)}</dd>
                        </div>
                    {/each}
                </dl>
                {#if overview.unread.length}
                    <p class="mt-3 text-sm">{t.archive.unread}</p>
                    <ul class="mt-1 text-sm text-muted-foreground">
                        {#each overview.unread as name (name)}
                            <li class="font-mono text-[0.92em] wrap-anywhere">{name}</li>
                        {/each}
                    </ul>
                {/if}
            </Section>
        {/if}
    </div>
</div>
