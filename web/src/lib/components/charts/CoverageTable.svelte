<!-- Stored, missing and "not in the archive" per type of attachment. -->
<script lang="ts">
    import type { CategoryCoverage } from '#lib/features/coverage/server.ts';
    import { number, percent, t } from '#lib/i18n/index.ts';

    let { categories }: { categories: CategoryCoverage[] } = $props();

    const PARTS = [
        { key: 'stored', label: t.coverage.stored, color: 'var(--color-primary)' },
        { key: 'missing', label: t.coverage.missing, color: 'var(--color-lost)' },
        { key: 'notInExport', label: t.coverage.notInExport, color: 'var(--color-border)' },
    ] as const;
</script>

<table class="w-full text-sm" data-testid="coverage">
    <caption class="sr-only">{t.coverage.byCategory}</caption>
    <thead class="text-xs text-muted-foreground">
        <tr class="align-bottom">
            <th class="pb-1.5 text-left font-medium">{t.coverage.type}</th>
            <td class="w-full max-sm:hidden"></td>
            {#each PARTS as { key, label, color } (key)}
                <th class="pb-1.5 pl-4 text-right font-medium sm:whitespace-nowrap">
                    <span class="mr-1 inline-block size-2.5 rounded-xs" style="background: {color}"
                    ></span>{label}
                </th>
            {/each}
        </tr>
    </thead>
    <tbody>
        {#each categories as row (row.category)}
            {const available = $derived(row.stored + row.missing)}
            <tr class="border-t">
                <th class="py-2 pr-4 text-left font-normal sm:whitespace-nowrap">
                    {t.categoriesMany[row.category]}
                </th>
                <td class="py-2 max-sm:hidden">
                    <span class="flex items-center gap-3">
                        <span class="flex h-2.5 min-w-16 flex-1 gap-px overflow-hidden rounded-xs">
                            {#each PARTS as { key, color } (key)}
                                {#if row[key]}
                                    <span
                                        class="min-w-0.5"
                                        style="flex: {row[key]} 1 0; background: {color}"
                                    ></span>
                                {/if}
                            {/each}
                        </span>
                        <span class="w-12 text-right figures text-muted-foreground">
                            {available ? percent(row.stored, available) : ''}
                        </span>
                    </span>
                </td>
                {#each PARTS as { key } (key)}
                    <td class={['py-2 pl-4 text-right figures', !row[key] && 'opacity-45']}>
                        {number(row[key])}
                    </td>
                {/each}
            </tr>
        {/each}
    </tbody>
</table>
