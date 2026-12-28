<script lang="ts">
    import { page } from '$app/state';
    import Archive from '@lucide/svelte/icons/archive';
    import ChartColumn from '@lucide/svelte/icons/chart-column';
    import HardDriveDownload from '@lucide/svelte/icons/hard-drive-download';
    import Info from '@lucide/svelte/icons/info';
    import Search from '@lucide/svelte/icons/search';
    import Users from '@lucide/svelte/icons/users';
    import X from '@lucide/svelte/icons/x';
    import { Virtualizer } from 'virtua/svelte';
    import { chatName, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import { shell } from '#lib/state/shell.svelte.ts';
    import type { Chat, ChatKind } from '#lib/types/api.ts';
    import { matcher } from '#lib/utils/filter.ts';
    import ChatRow from './ChatRow.svelte';
    import LanguageToggle from './LanguageToggle.svelte';

    let { chats }: { chats: Chat[] } = $props();

    const KINDS: (ChatKind | 'all')[] = ['all', 'dm', 'group', 'community', 'self'];
    const LINKS = [
        { href: '/search', label: t.nav.search, icon: Search },
        { href: '/stats', label: t.nav.stats, icon: ChartColumn },
        { href: '/people', label: t.nav.people, icon: Users },
        { href: '/archive', label: t.nav.archive, icon: Archive },
        { href: '/backup', label: t.nav.backup, icon: HardDriveDownload },
        { href: '/about', label: t.nav.aboutShort, icon: Info },
    ] as const;

    const shown = $derived.by(() => {
        const matches = matcher(shell.filter);
        return chats.filter(
            (chat) => (shell.kind === 'all' || chat.kind === shell.kind) && matches(chatName(chat)),
        );
    });
    const current = $derived(Number(page.params.chat));

    let list = $state<Virtualizer<Chat>>();
    let revealed = false;
    $effect(() => {
        // Once, for links from elsewhere: show where the open chat is in the list.
        if (!list || revealed) return;
        revealed = true;
        const index = shown.findIndex((chat) => chat.id === current);
        if (index > 5) requestAnimationFrame(() => list?.scrollToIndex(index, { align: 'center' }));
    });
</script>

<div class="flex h-full flex-col bg-sidebar">
    <div class="flex h-15 shrink-0 items-center gap-2 px-4">
        <a href={link('/')} class="flex items-center gap-2.5 rounded-md font-semibold">
            <img src={link('/icon.svg')} alt="" class="size-6" />
            {t.app}
        </a>
        <button
            type="button"
            onclick={() => (shell.palette = true)}
            class="ml-auto hidden h-9 items-center gap-2 rounded-lg px-2 text-xs text-muted-foreground hover:bg-accent hover:text-foreground lg:flex"
        >
            {t.nav.jump}
            <kbd class="rounded border px-1 font-mono text-[0.6875rem]">Ctrl K</kbd>
        </button>
        <div class="-mr-2 max-lg:ml-auto"><LanguageToggle /></div>
    </div>
    <nav aria-label={t.nav.label} class="flex px-2 pb-2 lg:gap-1">
        {#each LINKS as { href, label, icon: Icon } (href)}
            <a
                href={link(href)}
                aria-current={page.route.id?.startsWith(href) ? 'page' : undefined}
                class="flex h-12 flex-auto flex-col items-center justify-center gap-0.5 rounded-lg text-[0.6875rem] font-medium text-muted-foreground hover:bg-accent/60 hover:text-foreground aria-[current=page]:bg-accent aria-[current=page]:text-primary lg:text-xs"
            >
                <Icon class="size-4" />
                {label}
            </a>
        {/each}
    </nav>
    <div class="px-3">
        <div class="relative">
            <input
                type="search"
                bind:value={shell.filter}
                placeholder={t.chats.filter}
                aria-label={t.chats.filter}
                autocomplete="off"
                class="h-11 w-full rounded-lg border border-input bg-background px-3 text-sm placeholder:text-muted-foreground lg:h-9 [&::-webkit-search-cancel-button]:hidden"
            />
            {#if shell.filter}
                <button
                    type="button"
                    aria-label={t.chats.clear}
                    onclick={() => (shell.filter = '')}
                    class="absolute inset-y-0 right-0 grid w-10 place-items-center text-muted-foreground hover:text-foreground"
                >
                    <X class="size-4" />
                </button>
            {/if}
        </div>
        <div
            class="-mx-1 flex flex-wrap justify-between py-1"
            role="group"
            aria-label={t.chats.kind}
        >
            {#each KINDS as kind (kind)}
                <button
                    type="button"
                    aria-pressed={shell.kind === kind}
                    onclick={() => (shell.kind = kind)}
                    class="h-11 rounded-md px-1.5 text-[0.8125rem] text-muted-foreground hover:text-foreground aria-pressed:font-semibold aria-pressed:text-primary lg:h-8"
                >
                    {t.kindTabs[kind]}
                </button>
            {/each}
        </div>
    </div>
    <nav
        aria-label={t.nav.chats}
        class="min-h-0 flex-1 scrollbar-slim overflow-y-auto overscroll-contain border-t py-1"
        data-testid="chat-list"
    >
        {#if shown.length}
            <Virtualizer
                bind:this={list}
                data={shown}
                getKey={(chat) => chat.id}
                itemSize={64}
                ssrCount={Math.min(14, shown.length)}
            >
                {#snippet children(chat)}
                    <ChatRow {chat} active={chat.id === current} />
                {/snippet}
            </Virtualizer>
        {:else}
            <p class="px-4 py-6 text-sm text-muted-foreground">{t.chats.none}</p>
        {/if}
    </nav>
</div>
