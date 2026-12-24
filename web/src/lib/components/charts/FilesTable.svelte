<!-- Number and size of stored files by kind. -->
<script lang="ts">
    import { bytes, number, t } from '#lib/i18n/index.ts';
    import type { MediaKind } from '#lib/types/api.ts';

    let { files }: { files: { kind: MediaKind; files: number; bytes: number }[] } = $props();

    const total = $derived({
        files: files.reduce((sum, row) => sum + row.files, 0),
        bytes: files.reduce((sum, row) => sum + row.bytes, 0),
    });
</script>

<table class="w-full text-sm">
    <thead class="text-left text-xs text-muted-foreground">
        <tr>
            <th class="pb-1 font-medium">{t.coverage.type}</th>
            <th class="pb-1 text-right font-medium">{t.coverage.files}</th>
            <th class="pb-1 text-right font-medium">{t.coverage.size}</th>
        </tr>
    </thead>
    <tbody>
        {#each files as row (row.kind)}
            <tr class="border-t">
                <td class="py-2">{t.mediaKinds[row.kind]}</td>
                <td class="py-2 text-right figures">{number(row.files)}</td>
                <td class="py-2 text-right figures">{bytes(row.bytes)}</td>
            </tr>
        {/each}
        <tr class="border-t font-medium">
            <td class="py-2">{t.stats.total}</td>
            <td class="py-2 text-right figures">{number(total.files)}</td>
            <td class="py-2 text-right figures">{bytes(total.bytes)}</td>
        </tr>
    </tbody>
</table>
