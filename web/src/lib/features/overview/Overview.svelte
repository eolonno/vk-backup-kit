<script lang="ts">
    import Avatar from '#lib/components/common/Avatar.svelte';
    import Empty from '#lib/components/common/Empty.svelte';
    import Calendar from '#lib/components/charts/Calendar.svelte';
    import Figures from '#lib/components/charts/Figures.svelte';
    import MonthChart from '#lib/components/charts/MonthChart.svelte';
    import Section from '#lib/components/charts/Section.svelte';
    import WeekGrid from '#lib/components/charts/WeekGrid.svelte';
    import { chatName, bytes, number, percent, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { OverviewData } from './server.ts';

    let { data }: { data: OverviewData } = $props();

    let by = $state<'messages' | 'media'>('messages');
    const top = $derived(by === 'messages' ? data.topByMessages : data.topByMedia);
    const highest = $derived(top[0]?.[by] ?? 1);
</script>

<Figures
    label={t.overview.summary}
    items={[
        {
            label: t.overview.messages,
            value: number(data.messages),
            note: t.overview.own(percent(data.own, data.messages)),
        },
        {
            label: t.overview.chats,
            value: number(data.chats),
            note: t.overview.people(data.people),
        },
        { label: t.overview.files, value: number(data.files), note: bytes(data.bytes) },
        {
            label: t.overview.activeDays,
            value: number(data.activeDays),
            note: t.overview.ofDays(data.activity?.all.length ?? 0),
        },
    ]}
/>
{#if data.activity}
    <div class="flex flex-col gap-10">
        <Section title={t.stats.perMonth}><MonthChart activity={data.activity} /></Section>
        <Calendar activity={data.activity} />
    </div>
{:else}
    <Empty title={t.stats.noActivity} />
{/if}
<div class="grid grid-cols-1 gap-x-12 gap-y-10 @4xl:grid-cols-2">
    <Section title={by === 'messages' ? t.overview.topMessages : t.overview.topMedia}>
        {#snippet tools()}
            <div class="flex rounded-lg bg-muted p-0.5" role="group" aria-label={t.overview.showBy}>
                {#each [['messages', t.overview.byMessages], ['media', t.overview.byMedia]] as const as [key, label] (key)}
                    <button
                        type="button"
                        aria-pressed={by === key}
                        onclick={() => (by = key)}
                        class="h-10 rounded-md px-3 text-sm text-muted-foreground aria-pressed:bg-background aria-pressed:text-foreground aria-pressed:shadow-xs md:h-8 dark:aria-pressed:bg-accent"
                    >
                        {label}
                    </button>
                {/each}
            </div>
        {/snippet}
        <ol data-testid="top-chats">
            {#each top as chat (chat.id)}
                <li>
                    <a
                        href={link(`/chats/${chat.id}/stats`)}
                        class="-mx-2 flex items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-accent/60"
                    >
                        <Avatar
                            id={chat.id}
                            name={chatName(chat)}
                            class="size-8 text-[0.6875rem]"
                        />
                        <span class="min-w-0 flex-1">
                            <span class="flex items-baseline justify-between gap-3 text-sm">
                                <span class="truncate">{chatName(chat)}</span>
                                <span class="figures">{number(chat[by])}</span>
                            </span>
                            <span
                                class="mt-1 flex h-1.5 overflow-hidden rounded-xs bg-chart-other"
                                style="width: {Math.max(0.5, (chat[by] / highest) * 100)}%"
                            >
                                {#if by === 'messages'}
                                    <span
                                        class="bg-primary"
                                        style="width: {(chat.own / chat.messages) * 100}%"
                                        title={t.overview.own(percent(chat.own, chat.messages))}
                                    ></span>
                                {/if}
                            </span>
                        </span>
                    </a>
                </li>
            {/each}
        </ol>
    </Section>
    <WeekGrid rhythm={data.rhythm} />
</div>
