<!-- Messages per day of one year, a column per week. -->
<script lang="ts">
    import type { DailyCounts } from '#lib/features/activity.ts';
    import { fullDate, shortMonth, t, weekday } from '#lib/i18n/index.ts';
    import {
        busiestYear,
        calendarYear,
        shadeLimits,
        shadeOf,
        yearsOf,
    } from '#lib/utils/activity.ts';
    import Section from './Section.svelte';
    import Shades, { SHADES } from './Shades.svelte';

    interface Props {
        activity: DailyCounts;
        /** Makes the days links, for example to that day of a chat. */
        dayHref?: (iso: string) => string;
    }
    let { activity, dayHref }: Props = $props();

    const CELL = 14;
    const LEFT = 34;
    const TOP = 18;

    const years = $derived(yearsOf(activity));
    let chosen = $state<number>();
    const year = $derived(
        chosen !== undefined && years.includes(chosen) ? chosen : busiestYear(activity),
    );
    const days = $derived(calendarYear(activity, year));
    const limits = $derived(shadeLimits(days.map((day) => day.count ?? 0)));
    const total = $derived(days.reduce((sum, day) => sum + (day.count ?? 0), 0));
    const weeks = $derived(days.at(-1)!.week + 1);
</script>

<Section title={t.stats.calendar} hint={t.stats.yearTotal(total, year)}>
    {#snippet tools()}
        <Shades />
        <select
            aria-label={t.stats.year}
            value={year}
            onchange={(event) => (chosen = Number(event.currentTarget.value))}
            class="h-11 rounded-lg border border-input bg-background px-2 text-sm md:h-9"
        >
            {#each years as option (option)}<option value={option}>{option}</option>{/each}
        </select>
    {/snippet}
    <div class="scrollbar-slim overflow-x-auto pb-1">
        <svg
            viewBox="0 0 {LEFT + weeks * CELL} {TOP + 7 * CELL}"
            class="w-full min-w-176"
            role="img"
            aria-label="{t.stats.calendarHint}, {t.stats.yearTotal(total, year)}"
            data-testid="calendar"
        >
            {#each days as day (day.iso)}
                {#if day.iso.endsWith('-01')}
                    <text
                        x={LEFT + day.week * CELL}
                        y="10"
                        class="fill-muted-foreground text-[10px] @5xl:text-[8px] @7xl:text-[6.5px]"
                    >
                        {shortMonth(day.iso)}
                    </text>
                {/if}
            {/each}
            {#each [0, 2, 4] as row (row)}
                <text
                    x="0"
                    y={TOP + row * CELL + 10}
                    class="fill-muted-foreground text-[10px] @5xl:text-[8px] @7xl:text-[6.5px]"
                >
                    {weekday(row)}
                </text>
            {/each}
            {#snippet cell(day: (typeof days)[number])}
                <rect
                    x={LEFT + day.week * CELL}
                    y={TOP + day.weekday * CELL}
                    width={CELL - 2.5}
                    height={CELL - 2.5}
                    rx="2.5"
                    fill={day.count === null ? 'none' : SHADES[shadeOf(day.count, limits)]}
                    class={day.count === null
                        ? 'stroke-border'
                        : 'stroke-foreground stroke-0 hover:stroke-1'}
                >
                    <title>{t.stats.dayCount(day.count ?? 0, fullDate(day.iso))}</title>
                </rect>
            {/snippet}
            {#each days as day (day.iso)}
                {#if dayHref && day.count}
                    <a href={dayHref(day.iso)} tabindex="-1">{@render cell(day)}</a>
                {:else}
                    {@render cell(day)}
                {/if}
            {/each}
        </svg>
    </div>
</Section>
