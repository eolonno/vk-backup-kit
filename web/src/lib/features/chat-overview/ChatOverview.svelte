<script lang="ts">
    import { page } from '$app/state';
    import Avatar from '#lib/components/common/Avatar.svelte';
    import Empty from '#lib/components/common/Empty.svelte';
    import Calendar from '#lib/components/charts/Calendar.svelte';
    import CoverageTable from '#lib/components/charts/CoverageTable.svelte';
    import Figures from '#lib/components/charts/Figures.svelte';
    import FilesTable from '#lib/components/charts/FilesTable.svelte';
    import MonthChart from '#lib/components/charts/MonthChart.svelte';
    import Section from '#lib/components/charts/Section.svelte';
    import WeekGrid from '#lib/components/charts/WeekGrid.svelte';
    import { number, percent, shortDate, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { ChatOverviewData } from './server.ts';

    let { data }: { data: ChatOverviewData } = $props();

    const SHORT = 12;
    let all = $state(false);
    const people = $derived(all ? data.participants : data.participants.slice(0, SHORT));
    const chat = $derived(page.params.chat);
</script>

<Figures
    label={t.chatStats.summary}
    items={[
        { label: t.chatStats.messages, value: number(data.messages) },
        {
            label: t.chatStats.share,
            value: percent(data.own, data.messages),
            note: t.chats.messages(data.own),
        },
        ...(data.firstDate && data.lastDate
            ? [
                  {
                      label: t.chatStats.period,
                      value: shortDate(data.firstDate),
                      note: t.chatStats.until(shortDate(data.lastDate)),
                  },
              ]
            : []),
        {
            label: t.chatStats.activeDays,
            value: number(data.activeDays),
            note: t.chatStats.streak(data.longestStreak),
        },
    ]}
/>
{#if data.activity}
    <div class="flex flex-col gap-10">
        <Section title={t.stats.perMonth}><MonthChart activity={data.activity} /></Section>
        <Calendar activity={data.activity} dayHref={(iso) => link(`/chats/${chat}?date=${iso}`)} />
    </div>
{:else}
    <Empty title={t.stats.noActivity} />
{/if}
<div class="grid grid-cols-1 gap-x-12 gap-y-10 @4xl:grid-cols-2">
    <Section title="{t.chatStats.participants} ({number(data.participantCount)})">
        <ol data-testid="participants">
            {#each people as person (person.id ?? `${person.own} ${person.name}`)}
                <li class="flex items-center gap-3 py-1.5">
                    <Avatar
                        id={person.id ?? 0}
                        name={person.name}
                        class="size-8 text-[0.6875rem]"
                    />
                    <span class="min-w-0 flex-1">
                        <span class="flex items-baseline justify-between gap-3 text-sm">
                            {#if person.own || person.id !== null}
                                <a
                                    href={link(
                                        person.own
                                            ? `/search?chat=${chat}&sender=me`
                                            : `/people/${person.id}`,
                                    )}
                                    class="truncate hover:underline"
                                >
                                    {person.own ? t.you : person.name || t.unknownSender}
                                </a>
                            {:else}
                                <span class="truncate">{person.name || t.unknownSender}</span>
                            {/if}
                            <span class="figures whitespace-nowrap">
                                {number(person.messages)}
                                <span class="inline-block w-13 text-right text-muted-foreground">
                                    {percent(person.messages, data.messages)}
                                </span>
                            </span>
                        </span>
                        <span
                            class={[
                                'mt-1 block h-1.5 rounded-xs',
                                person.own ? 'bg-primary' : 'bg-chart-other',
                            ]}
                            style="width: {Math.max(0.5, (person.messages / data.messages) * 100)}%"
                        ></span>
                    </span>
                </li>
            {/each}
        </ol>
        {#if !all && data.participants.length > SHORT}
            <button
                type="button"
                onclick={() => (all = true)}
                class="mt-1 min-h-11 rounded-lg text-sm font-medium text-primary hover:underline"
            >
                {t.chatStats.participantsMore(data.participants.length - SHORT)}
            </button>
        {/if}
    </Section>
    <WeekGrid rhythm={data.rhythm} />
    <Section title={t.chatStats.attachments}>
        {#if data.media.total}
            <CoverageTable categories={data.media.categories} />
        {:else}
            <p class="text-muted-foreground">{t.chatStats.noAttachments}</p>
        {/if}
    </Section>
    {#if data.files.length}
        <Section title={t.coverage.storage}><FilesTable files={data.files} /></Section>
    {/if}
</div>
