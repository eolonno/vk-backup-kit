<script lang="ts">
    import CoverageTable from '#lib/components/charts/CoverageTable.svelte';
    import FilesTable from '#lib/components/charts/FilesTable.svelte';
    import Section from '#lib/components/charts/Section.svelte';
    import Note from '#lib/components/common/Note.svelte';
    import { number, percent, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { CoverageData } from './server.ts';

    let { data }: { data: CoverageData } = $props();

    const available = $derived(data.stored + data.missing);
</script>

<div class="max-w-prose">
    <p class="text-xl font-semibold tracking-tight">{percent(data.stored, available)}</p>
    <p>{t.coverage.intro(number(data.stored), number(available))}</p>
    {#if data.notInExport}
        <p class="text-muted-foreground">{t.coverage.excluded(data.notInExport)}</p>
    {/if}
    {#if data.missing}
        <a
            href={link('/backup')}
            class="mt-1 inline-flex min-h-11 items-center font-medium text-primary hover:underline"
        >
            {t.coverage.toBackup}
        </a>
    {/if}
</div>
<Section title={t.coverage.byCategory}><CoverageTable categories={data.categories} /></Section>
<div class="grid grid-cols-1 gap-x-12 gap-y-10 @4xl:grid-cols-2">
    <Section title={t.coverage.whyMissing}>
        {#if data.reasons.length}
            <ul class="divide-y">
                {#each data.reasons as { reason, count, categories } (reason)}
                    <li class="flex items-baseline gap-4 py-3 first:pt-0">
                        <div class="min-w-0 flex-1">
                            <p class="text-sm font-medium">{t.reasons[reason]}</p>
                            <p class="text-sm text-muted-foreground">
                                <Note text={t.reasonHelp[reason]} />
                            </p>
                            <p class="mt-1 text-xs text-muted-foreground">
                                {categories
                                    .map(
                                        (c) => `${t.categoriesMany[c.category]} ${number(c.count)}`,
                                    )
                                    .join(', ')}
                            </p>
                        </div>
                        <span class="figures">{number(count)}</span>
                    </li>
                {/each}
            </ul>
        {:else}
            <p class="text-muted-foreground">{t.coverage.nothingMissing}</p>
        {/if}
    </Section>
    <Section title={t.coverage.storage} hint={t.coverage.storageHint}>
        <FilesTable files={data.files} />
    </Section>
</div>
