<!-- Messages per weekday and hour. -->
<script lang="ts">
    import { page } from '$app/state';
    import type { Rhythm } from '#lib/features/activity.ts';
    import { count, hourLabel, t, weekday, zoneName } from '#lib/i18n/index.ts';
    import Section from './Section.svelte';

    let { rhythm }: { rhythm: Rhythm } = $props();

    const highest = $derived(Math.max(1, ...rhythm.counts));
    const busiest = $derived(rhythm.counts.indexOf(highest));
    const perHour = $derived(
        Array.from({ length: 24 }, (_, hour) =>
            [0, 1, 2, 3, 4, 5, 6].reduce((sum, d) => sum + rhythm.counts[d * 24 + hour]!, 0),
        ),
    );
    const busiestHour = $derived(Math.max(1, ...perHour));
    const zone = $derived(zoneName(page.data.info?.timezone ?? ''));

    const COLUMNS = 'grid grid-cols-[2.25rem_repeat(24,minmax(0,1fr))] gap-0.5';
</script>

<Section title={t.stats.rhythm} hint={t.stats.rhythmHint(zone)}>
    <div
        role="img"
        aria-label="{t.stats.rhythm}. {t.stats.busiest(
            weekday(Math.floor(busiest / 24), 'long'),
            hourLabel(busiest % 24),
        )}"
        data-testid="rhythm"
    >
        <div class={[COLUMNS, 'h-14 items-end pb-1']}>
            <span></span>
            {#each perHour as n, hour (hour)}
                <span
                    class="rounded-t-xs bg-chart-other"
                    style="height: {(n / busiestHour) * 100}%"
                    title="{hourLabel(hour)}: {count(n, 'message', 'messages')}"
                ></span>
            {/each}
        </div>
        {#each [0, 1, 2, 3, 4, 5, 6] as day (day)}
            <div class={[COLUMNS, 'mb-0.5']}>
                <span class="self-center text-xs text-muted-foreground">{weekday(day)}</span>
                {#each { length: 24 }, hour (hour)}
                    {const n = $derived(rhythm.counts[day * 24 + hour]!)}
                    <span
                        class="h-6 rounded-[3px]"
                        style="background: color-mix(in oklab, var(--color-primary) {Math.round(
                            Math.sqrt(n / highest) * 100,
                        )}%, var(--color-muted))"
                        title="{weekday(day, 'long')}, {hourLabel(hour)}: {count(
                            n,
                            'message',
                            'messages',
                        )}"
                    ></span>
                {/each}
            </div>
        {/each}
        <div class={[COLUMNS, 'figures text-[0.6875rem] text-muted-foreground']}>
            <span></span>
            {#each { length: 24 }, hour (hour)}
                <span class="overflow-visible">{hour % 6 ? '' : hourLabel(hour)}</span>
            {/each}
        </div>
    </div>
    <p class="mt-2 text-sm text-muted-foreground">
        {t.stats.busiest(weekday(Math.floor(busiest / 24), 'long'), hourLabel(busiest % 24))}
    </p>
</Section>
