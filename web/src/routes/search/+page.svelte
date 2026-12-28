<script lang="ts">
    import { goto } from '$app/navigation';
    import { navigating } from '$app/state';
    import Search from '@lucide/svelte/icons/search';
    import { api, query } from '#lib/api.ts';
    import Empty from '#lib/components/common/Empty.svelte';
    import Picker from '#lib/components/common/Picker.svelte';
    import SearchResults from '#lib/components/search/SearchResults.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { chatName, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import { matcher } from '#lib/utils/filter.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();

    const filter = $derived(data.filter);
    const params = $derived({
        q: filter.text,
        chat: filter.chat,
        sender: filter.sender,
        from: filter.from,
        to: filter.to,
    });
    const filtered = $derived(
        [filter.chat, filter.sender, filter.from, filter.to].some((value) => value !== undefined),
    );

    const chosenChat = $derived(data.chats.find((chat) => chat.id === filter.chat));

    let field = $state<HTMLInputElement>();
    let timer: ReturnType<typeof setTimeout> | undefined;

    /** The address is the state of this page: every change goes through it. */
    function change(next: Partial<Record<keyof typeof params, string>>) {
        clearTimeout(timer);
        const text = field?.value ?? filter.text;
        void goto(link(`/search${query({ ...params, q: text, ...next })}`), {
            replace: true,
            reset: false,
        });
    }

    function typed() {
        clearTimeout(timer);
        timer = setTimeout(() => change({}), 250);
    }

    $effect(() => {
        field?.focus();
        return () => clearTimeout(timer);
    });

    function findChats(text: string) {
        const matches = matcher(text);
        return data.chats
            .filter((chat) => matches(chatName(chat)))
            .slice(0, 30)
            .map((chat) => ({ id: chat.id, name: chatName(chat) }));
    }

    async function findPeople(text: string, signal: AbortSignal) {
        const people = await api.people(text, filter.chat, signal);
        return people.flatMap(({ id, name, own }) => (id === null || own ? [] : [{ id, name }]));
    }

    const DATE =
        'h-11 min-w-0 rounded-lg max-md:flex-1 border border-input bg-background px-2 text-foreground md:h-9';
</script>

<svelte:head>
    <title>{filter.text ? `${filter.text}, ${t.search.title}` : t.search.title}</title>
</svelte:head>

<PageHeader>
    <h1 class="sr-only">{t.search.title}</h1>
    <form
        role="search"
        class="relative w-full max-w-2xl"
        onsubmit={(event) => {
            event.preventDefault();
            change({});
        }}
    >
        <Search
            class="pointer-events-none absolute top-1/2 left-3 size-4.5 -translate-y-1/2 text-muted-foreground"
        />
        <input
            bind:this={field}
            type="search"
            name="q"
            data-search-field
            value={filter.text}
            oninput={typed}
            maxlength="200"
            autocomplete="off"
            placeholder={t.search.placeholder}
            aria-label={t.search.label}
            class="h-11 w-full rounded-lg border border-input bg-card pr-3 pl-10 placeholder:text-muted-foreground"
        />
    </form>
</PageHeader>
<div class="flex flex-wrap items-center gap-2 border-b px-4 py-2 md:px-8">
    <Picker
        label={t.search.chat}
        placeholder={t.search.findChat}
        none={t.chats.none}
        value={filter.chat === undefined ? '' : String(filter.chat)}
        current={chosenChat ? chatName(chosenChat) : t.search.anyChat}
        fixed={[{ value: '', label: t.search.anyChat }]}
        find={findChats}
        onchoose={(chat) => change({ chat })}
    />
    <Picker
        label={t.search.sender}
        placeholder={t.search.findPerson}
        none={t.palette.none}
        value={filter.sender === undefined ? '' : String(filter.sender)}
        current={filter.sender === 'me'
            ? t.search.me
            : filter.sender === undefined
              ? t.search.anyone
              : (data.senderName ?? t.unknownSender)}
        fixed={[
            { value: '', label: t.search.anyone },
            { value: 'me', label: t.search.me },
        ]}
        find={findPeople}
        onchoose={(sender) => change({ sender })}
    />
    <div class="flex gap-2 max-md:w-full max-md:flex-wrap">
        <label
            class="flex min-w-0 items-center gap-1.5 text-sm text-muted-foreground max-md:flex-1 max-md:basis-40"
        >
            <span class="max-md:w-9">{t.search.from}</span>
            <input
                type="date"
                value={filter.from ?? ''}
                max={filter.to}
                onchange={(event) => change({ from: event.currentTarget.value })}
                class={DATE}
            />
        </label>
        <label
            class="flex min-w-0 items-center gap-1.5 text-sm text-muted-foreground max-md:flex-1 max-md:basis-40"
        >
            <span class="max-md:w-9">{t.search.to}</span>
            <input
                type="date"
                value={filter.to ?? ''}
                min={filter.from}
                onchange={(event) => change({ to: event.currentTarget.value })}
                class={DATE}
            />
        </label>
    </div>
    {#if filtered}
        <button
            type="button"
            onclick={() => change({ chat: '', sender: '', from: '', to: '' })}
            class="h-11 rounded-lg px-2 text-sm font-medium text-primary hover:underline md:h-9"
        >
            {t.search.reset}
        </button>
    {/if}
</div>
<div
    class={[
        'min-h-0 flex-1 scrollbar-slim overflow-y-auto transition-opacity',
        navigating.to?.route.id === '/search' && 'opacity-60',
    ]}
    data-testid="search-results"
>
    {#if !data.info.hasText}
        <Empty title={t.search.none} hint={t.search.noText} />
    {:else if !filter.text.trim()}
        <Empty title={t.search.start} hint={t.search.startHint} />
    {:else if !data.page.total}
        <Empty title={t.search.none} hint={t.search.noneHint} />
    {:else}
        {#key data.page}
            <SearchResults
                initial={data.page}
                {params}
                onchat={filter.chat === undefined
                    ? (chat) => change({ chat: String(chat) })
                    : undefined}
            />
        {/key}
    {/if}
</div>
