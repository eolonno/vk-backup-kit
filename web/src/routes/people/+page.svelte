<script lang="ts">
    import { untrack } from 'svelte';
    import { query } from '#lib/api.ts';
    import Avatar from '#lib/components/common/Avatar.svelte';
    import Empty from '#lib/components/common/Empty.svelte';
    import ListPage from '#lib/components/common/ListPage.svelte';
    import Tabs from '#lib/components/common/Tabs.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { shortDate, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import { PEOPLE_KINDS, type PeopleKind } from '#lib/types/api.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();
    const filter = $derived(data.filter);
    const list = $derived(data.list);

    let text = $state(untrack(() => data.filter.text));

    const address = (text: string, kind: PeopleKind, page = 1) =>
        link(
            `/people${query({ q: text, kind: kind === 'all' ? null : kind, page: page > 1 ? page : null })}`,
        );
</script>

<svelte:head><title>{t.people.title}</title></svelte:head>

<PageHeader>
    <h1 class="font-semibold">{t.people.title}</h1>
    {#snippet tools()}
        <Tabs
            label={t.people.kind}
            class="flex-wrap [&>a]:px-2 md:[&>a]:px-3"
            items={PEOPLE_KINDS.map((kind) => ({
                href: address(text, kind),
                label: t.people.kinds[kind],
                active: filter.kind === kind,
            }))}
        />
    {/snippet}
</PageHeader>
<ListPage
    bind:text
    shown={filter.text}
    filters={{ kind: filter.kind === 'all' ? null : filter.kind }}
    address={(text, page) => address(text, filter.kind, page)}
    label={t.people.find}
    page={list.page}
    pages={list.pages}
>
    <p class="pt-3 text-sm text-muted-foreground" role="status">
        {t.people.count(list.total)}
    </p>
    {#if list.people.length}
        <ul
            class="-mx-2 mt-2 grid grid-cols-1 gap-x-6 @4xl:grid-cols-2 @7xl:grid-cols-3"
            data-testid="people"
        >
            {#each list.people as person (person.id)}
                <li>
                    <a
                        href={link(`/people/${person.id}`)}
                        class="flex min-h-14 items-center gap-3 rounded-lg px-2 py-2 hover:bg-accent/60 focus-visible:-outline-offset-2"
                    >
                        <Avatar id={person.id} name={person.name} class="size-9 text-xs" />
                        <span class="min-w-0 flex-1">
                            <span class="block truncate text-sm font-medium">
                                {person.name}
                            </span>
                            <span class="block text-[0.8125rem] text-muted-foreground">
                                {person.messages
                                    ? t.people.wrote(person.messages)
                                    : t.people.silent}{person.friend
                                    ? `, ${t.people.isFriend}`
                                    : ''}
                                {#if person.lastDate}
                                    <span aria-hidden="true">·</span>
                                    <time datetime={person.lastDate}>
                                        {shortDate(person.lastDate)}
                                    </time>
                                {/if}
                            </span>
                        </span>
                    </a>
                </li>
            {/each}
        </ul>
    {:else}
        <Empty title={t.people.none} />
    {/if}
</ListPage>
