<script lang="ts">
    import { goto } from '$app/navigation';
    import { query } from '#lib/api.ts';
    import Avatar from '#lib/components/common/Avatar.svelte';
    import Empty from '#lib/components/common/Empty.svelte';
    import Tabs from '#lib/components/common/Tabs.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { shortDate, t } from '#lib/i18n/index.ts';
    import { PEOPLE_KINDS, type PeopleKind } from '#lib/types/api.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();
    const filter = $derived(data.filter);
    const list = $derived(data.list);

    let field = $state<HTMLInputElement>();
    let timer: ReturnType<typeof setTimeout> | undefined;

    const address = (text: string, kind: PeopleKind, page = 1) =>
        `/people${query({ q: text, kind: kind === 'all' ? null : kind, page: page > 1 ? page : null })}`;

    /** The address is the state of this page. */
    function search() {
        clearTimeout(timer);
        void goto(address(field?.value ?? '', filter.kind), { replace: true, reset: false });
    }

    function typed() {
        clearTimeout(timer);
        timer = setTimeout(search, 250);
    }

    $effect(() => () => clearTimeout(timer));

    const STEP = 'flex h-11 items-center rounded-lg px-3 font-medium text-primary hover:underline';
</script>

<svelte:head><title>{t.people.title}</title></svelte:head>

<PageHeader>
    <h1 class="font-semibold">{t.people.title}</h1>
    {#snippet tools()}
        <Tabs
            label={t.people.kind}
            class="[&>a]:px-2 md:[&>a]:px-3"
            items={PEOPLE_KINDS.map((kind) => ({
                href: address(filter.text, kind),
                label: t.people.kinds[kind],
                active: filter.kind === kind,
            }))}
        />
    {/snippet}
</PageHeader>
<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto">
    <div class="max-w-3xl px-2 py-4 md:px-6">
        <form
            role="search"
            class="px-2"
            onsubmit={(event) => {
                event.preventDefault();
                search();
            }}
        >
            <input
                bind:this={field}
                type="search"
                value={filter.text}
                oninput={typed}
                maxlength="200"
                placeholder={t.people.find}
                aria-label={t.people.find}
                autocomplete="off"
                data-search-field
                class="h-11 w-full rounded-lg border border-input bg-background px-3 text-sm placeholder:text-muted-foreground"
            />
        </form>
        <p class="px-2 pt-3 text-sm text-muted-foreground" role="status">
            {t.people.count(list.total)}
        </p>
        {#if list.people.length}
            <ul class="mt-1" data-testid="people">
                {#each list.people as person (person.id)}
                    <li>
                        <a
                            href="/people/{person.id}"
                            class="flex min-h-14 items-center gap-3 rounded-lg px-2 py-2 hover:bg-accent/60 focus-visible:-outline-offset-2"
                        >
                            <Avatar id={person.id} name={person.name} class="size-9 text-xs" />
                            <span class="min-w-0 flex-1">
                                <span class="block truncate text-sm font-medium">
                                    {person.name}
                                </span>
                                <span class="block truncate text-[0.8125rem] text-muted-foreground">
                                    {person.messages
                                        ? t.chats.messages(person.messages)
                                        : t.people.silent}{person.friend
                                        ? `, ${t.people.isFriend}`
                                        : ''}
                                </span>
                            </span>
                            {#if person.lastDate}
                                <time
                                    datetime={person.lastDate}
                                    class="shrink-0 text-xs text-muted-foreground"
                                >
                                    {shortDate(person.lastDate)}
                                </time>
                            {/if}
                        </a>
                    </li>
                {/each}
            </ul>
        {:else}
            <Empty title={t.people.none} />
        {/if}
        {#if list.pages > 1}
            <nav aria-label={t.people.pages} class="flex items-center gap-2 px-2 pt-3 text-sm">
                {#if list.page > 1}
                    <a
                        href={address(
                            filter.text,
                            filter.kind,
                            Math.min(list.page - 1, list.pages),
                        )}
                        class={STEP}
                    >
                        {t.media.previous}
                    </a>
                {/if}
                <span class="text-muted-foreground">{t.people.pageOf(list.page, list.pages)}</span>
                {#if list.page < list.pages}
                    <a href={address(filter.text, filter.kind, list.page + 1)} class={STEP}>
                        {t.media.next}
                    </a>
                {/if}
            </nav>
        {/if}
    </div>
</div>
