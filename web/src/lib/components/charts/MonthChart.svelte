<!-- Messages per month, one's own at the bottom of each bar. -->
<script lang="ts">
    import { BarChart } from 'layerchart/svg';
    import { Tooltip } from 'layerchart';
    import type { DailyCounts } from '#lib/features/activity.ts';
    import { compact, monthName, number, shortMonth, t } from '#lib/i18n/index.ts';
    import { perMonth, type MonthCount } from '#lib/utils/activity.ts';

    let { activity }: { activity: DailyCounts } = $props();

    const months = $derived(perMonth(activity));
    // One label per year, and fewer when there are many years.
    const years = $derived(months.filter((m) => m.month.endsWith('-01')).map((m) => m.month));
    let width = $state(0);
    const step = $derived(Math.max(1, Math.ceil(years.length / Math.max(1, width / 60))));
    // Short chats get a label per month instead.
    const short = $derived(months.length <= 12);
    const ticks = $derived(
        short ? months.map((m) => m.month) : years.filter((_, i) => i % step === 0),
    );
    const series = [
        { key: 'own', label: t.stats.own, color: 'var(--color-primary)' },
        { key: 'others', label: t.stats.others, color: 'var(--color-chart-other)' },
    ];
</script>

<div class="flex gap-4 pb-2 text-xs text-muted-foreground">
    {#each series as { key, label, color } (key)}
        <span class="flex items-center gap-1.5">
            <span class="size-2.5 rounded-xs" style="background: {color}"></span>{label}
        </span>
    {/each}
</div>
<div
    class="h-60 [--color-surface-100:var(--background)] @7xl:h-44"
    style="max-width: {months.length * 5 + 4}rem"
    bind:clientWidth={width}
    data-testid="month-chart"
    aria-hidden="true"
>
    <BarChart
        data={months}
        x="month"
        {series}
        seriesLayout="stack"
        yNice
        bandPadding={months.length > 60 ? 0.15 : 0.3}
        padding={{ left: 40, bottom: 24, top: 8 }}
        props={{
            xAxis: {
                ticks,
                tickMarks: false,
                format: (month: string) => (short ? shortMonth(`${month}-01`) : month.slice(0, 4)),
            },
            yAxis: { ticks: 4, tickMarks: false, format: (n: number) => compact(n) },
            bars: { radius: months.length > 60 ? 0 : 2, strokeWidth: 0 },
        }}
    >
        {#snippet tooltip()}
            <Tooltip.Root>
                {#snippet children({ data }: { data: MonthCount })}
                    <Tooltip.Header>{monthName(data.month)}</Tooltip.Header>
                    <Tooltip.List>
                        <Tooltip.Item label={t.stats.own} value={number(data.own)} />
                        <Tooltip.Item label={t.stats.others} value={number(data.others)} />
                        <Tooltip.Separator />
                        <Tooltip.Item
                            label={t.stats.total}
                            value={number(data.own + data.others)}
                        />
                    </Tooltip.List>
                {/snippet}
            </Tooltip.Root>
        {/snippet}
    </BarChart>
</div>
<details class="mt-2 text-sm">
    <summary class="w-fit cursor-pointer rounded text-muted-foreground hover:text-foreground">
        {t.stats.showTable}
    </summary>
    <div class="mt-2 max-h-72 scrollbar-slim overflow-y-auto">
        <table class="w-full max-w-md">
            <caption class="sr-only">{t.stats.perMonth}</caption>
            <thead class="sticky top-0 bg-background text-left text-xs text-muted-foreground">
                <tr>
                    <th class="py-1 font-medium">{t.stats.month}</th>
                    <th class="py-1 text-right font-medium">{t.stats.own}</th>
                    <th class="py-1 text-right font-medium">{t.stats.others}</th>
                </tr>
            </thead>
            <tbody>
                {#each months.toReversed() as { month, own, others } (month)}
                    <tr class="border-t">
                        <td class="py-1">{monthName(month)}</td>
                        <td class="py-1 text-right figures">{number(own)}</td>
                        <td class="py-1 text-right figures">{number(others)}</td>
                    </tr>
                {/each}
            </tbody>
        </table>
    </div>
</details>
