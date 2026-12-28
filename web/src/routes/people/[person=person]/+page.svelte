<script lang="ts">
    import ExternalLink from '@lucide/svelte/icons/external-link';
    import Search from '@lucide/svelte/icons/search';
    import Figures from '#lib/components/charts/Figures.svelte';
    import Section from '#lib/components/charts/Section.svelte';
    import Avatar from '#lib/components/common/Avatar.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { chatName, number, shortDate, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { PersonNote } from '#lib/types/api.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();
    const person = $derived(data.person);

    const facts = $derived.by(() => {
        const { friend, request, subscribed } = person;
        const list: string[] = [];
        if (friend?.current)
            list.push(
                friend.since ? t.people.friendSince(shortDate(friend.since)) : t.people.friend,
            );
        else if (friend) list.push(t.people.formerFriend);
        if (request) list.push(t.people.request);
        if (subscribed) list.push(t.people.subscribed);
        return list;
    });

    const LINK =
        'inline-flex min-h-11 items-center gap-2 text-sm font-medium text-primary hover:underline';
</script>

<svelte:head><title>{person.name}</title></svelte:head>

{#snippet notes(title: string, items: PersonNote[], empty: string)}
    {#if items.length}
        <Section title="{title} ({number(items.length)})">
            <ul class="divide-y text-sm">
                {#each items as item, i (i)}
                    <li class="flex items-baseline gap-4 py-3">
                        <span class="min-w-0 flex-1 wrap-anywhere whitespace-pre-line">
                            {#if item.text}{item.text}{:else}<span class="text-muted-foreground">
                                    {item.text === null ? t.people.textLeftOut : empty}
                                </span>{/if}
                            {#if !item.current}
                                <span class="block text-xs text-muted-foreground">
                                    {t.people.notCurrent}
                                </span>
                            {/if}
                        </span>
                        {#if item.date}
                            <time
                                datetime={item.date}
                                class="shrink-0 text-xs text-muted-foreground"
                            >
                                {shortDate(item.date)}
                            </time>
                        {/if}
                    </li>
                {/each}
            </ul>
        </Section>
    {/if}
{/snippet}

<PageHeader>
    <Avatar id={person.id} name={person.name} class="size-9 text-xs" />
    <div class="min-w-0">
        <h1 class="truncate leading-tight font-semibold">{person.name}</h1>
        <p class="truncate text-xs text-muted-foreground">
            <a href={link('/people')} class="hover:underline focus-visible:-outline-offset-2">
                {t.people.title}
            </a>
            / {person.id < 0 ? t.kinds.community : t.people.person}
        </p>
    </div>
</PageHeader>
<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto">
    <div class="page-body py-6 md:py-8">
        <div class="flex flex-col gap-8">
            <div class="flex flex-col gap-1">
                {#each facts as fact (fact)}<p>{fact}</p>{/each}
                {#if person.otherNames.length}
                    <p class="wrap-anywhere text-muted-foreground">
                        {t.people.otherNames}
                        <span class="text-foreground">{person.otherNames.join(', ')}</span>
                    </p>
                {/if}
                <div class="flex flex-wrap gap-x-6">
                    {#if person.messages}
                        <a href={link(`/search?sender=${person.id}`)} class={LINK}>
                            <Search class="size-4" />{t.people.search}
                        </a>
                    {/if}
                    <a href={person.link} target="_blank" rel="noreferrer" class={LINK}>
                        <ExternalLink class="size-4" />{t.media.openOriginal}
                    </a>
                </div>
            </div>
            {#if person.messages}
                <Figures
                    label={t.chatStats.summary}
                    items={[
                        { label: t.people.written, value: number(person.messages) },
                        ...(person.firstDate && person.lastDate
                            ? [
                                  { label: t.people.first, value: shortDate(person.firstDate) },
                                  { label: t.people.last, value: shortDate(person.lastDate) },
                              ]
                            : []),
                    ]}
                />
            {:else}
                <p class="text-muted-foreground">{t.people.noMessages}</p>
            {/if}
            <div class="grid grid-cols-1 items-start gap-x-12 gap-y-8 @4xl:grid-cols-2">
                {#if person.chats.length}
                    <Section title="{t.people.chats} ({number(person.chats.length)})">
                        <ul data-testid="person-chats">
                            {#each person.chats as chat (chat.id)}
                                <li>
                                    <a
                                        href={link(`/chats/${chat.id}`)}
                                        class="-mx-2 flex min-h-12 items-center gap-3 rounded-lg px-2 hover:bg-accent/60"
                                    >
                                        <Avatar
                                            id={chat.id}
                                            name={chatName(chat)}
                                            class="size-8 text-[0.6875rem]"
                                        />
                                        <span class="min-w-0 flex-1 truncate text-sm">
                                            {chatName(chat)}
                                        </span>
                                        <span
                                            class="shrink-0 figures text-sm text-muted-foreground"
                                        >
                                            {t.chats.messages(chat.messages)}
                                        </span>
                                    </a>
                                </li>
                            {/each}
                        </ul>
                    </Section>
                {/if}
                {@render notes(t.people.gifts, person.gifts, t.people.giftOnly)}
                {@render notes(t.people.comments, person.comments, t.chat.noText)}
            </div>
        </div>
    </div>
</div>
