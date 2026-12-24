<!-- Photos and videos of one message, in rows of equal height with their real proportions. -->
<script lang="ts">
    import Thumb from '#lib/components/media/Thumb.svelte';
    import { fullDate, t } from '#lib/i18n/index.ts';
    import type { Attachment, MediaFile } from '#lib/types/api.ts';
    import { clampRatio, mosaicRows, ratioOf } from '#lib/utils/mosaic.ts';

    interface Props {
        items: (Attachment & { file: MediaFile })[];
        date: string | null;
        /** Where the media viewer opens. */
        href: (id: number) => string;
        onopen: (id: number, event: MouseEvent) => void;
    }
    let { items, date, href, onopen }: Props = $props();

    // Videos tell their size only when they load.
    let learned = $state<Record<number, number>>({});
    const ratios = $derived(
        items.map((item) => clampRatio(learned[item.id] ?? ratioOf(item.file))),
    );
    const rows = $derived.by(() => {
        let start = 0;
        return mosaicRows(ratios).map((size) => {
            const row = items
                .slice(start, start + size)
                .map((item, i) => ({ item, ratio: ratios[start + i]! }));
            start += size;
            return row;
        });
    });
    // In rem. A single picture is at most 22 high and 26 wide.
    const width = $derived(items.length === 1 ? Math.min(26, 22 * ratios[0]!) : 26);
</script>

<div class="flex max-w-full flex-col gap-0.5 overflow-hidden rounded-xl" style="width: {width}rem">
    {#each rows as row (row[0]!.item.id)}
        <div class="flex gap-0.5">
            {#each row as { item, ratio } (item.id)}
                <a
                    href={href(item.id)}
                    onclick={(event) => onopen(item.id, event)}
                    aria-label={t.media.open(
                        t.categories[item.file.kind === 'video' ? 'video' : 'photo'],
                        date ? fullDate(date) : '',
                    )}
                    data-testid="album-item"
                    class="relative block min-w-0 overflow-hidden focus-visible:-outline-offset-2"
                    style="flex: {ratio} 1 0; aspect-ratio: {ratio}"
                >
                    <Thumb
                        file={item.file}
                        size={row.length > 2 ? 320 : 640}
                        onratio={(value) => {
                            if (!item.file.width) learned[item.id] = value;
                        }}
                    />
                </a>
            {/each}
        </div>
    {/each}
</div>
