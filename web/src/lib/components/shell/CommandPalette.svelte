<script lang="ts">
    import { goto } from '$app/navigation';
    import { Command, Dialog } from 'bits-ui';
    import Archive from '@lucide/svelte/icons/archive';
    import ChartColumn from '@lucide/svelte/icons/chart-column';
    import HardDriveDownload from '@lucide/svelte/icons/hard-drive-download';
    import House from '@lucide/svelte/icons/house';
    import Info from '@lucide/svelte/icons/info';
    import Search from '@lucide/svelte/icons/search';
    import Users from '@lucide/svelte/icons/users';
    import Avatar from '#lib/components/common/Avatar.svelte';
    import { featureHref, featuresOf } from '#lib/features/registry.ts';
    import { chatName, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import { shell } from '#lib/state/shell.svelte.ts';
    import type { Chat } from '#lib/types/api.ts';
    import { matcher } from '#lib/utils/filter.ts';

    let { chats }: { chats: Chat[] } = $props();

    const PAGES: { href: `/${string}`; label: string; icon: typeof House }[] = [
        { href: '/', label: t.nav.home, icon: House },
        { href: '/search', label: t.nav.search, icon: Search },
        ...featuresOf('archive').map((feature) => ({
            href: featureHref('/stats', feature),
            label: `${t.nav.stats}: ${feature.title()}`,
            icon: ChartColumn,
        })),
        { href: '/people', label: t.nav.people, icon: Users },
        { href: '/archive', label: t.nav.archive, icon: Archive },
        { href: '/backup', label: t.nav.backup, icon: HardDriveDownload },
        { href: '/about', label: t.nav.about, icon: Info },
    ];

    let text = $state('');
    const matches = $derived(matcher(text));
    const foundChats = $derived(chats.filter((chat) => matches(chatName(chat))).slice(0, 12));
    const foundPages = $derived(PAGES.filter((entry) => matches(entry.label)));

    function open(path: `/${string}`) {
        shell.palette = false;
        void goto(link(path));
    }

    const ITEM =
        'flex min-h-11 cursor-pointer items-center gap-3 rounded-lg px-2 text-sm data-selected:bg-accent';
    const HEADING = 'px-2 pt-3 pb-1 text-xs text-muted-foreground';
</script>

<Dialog.Root
    bind:open={shell.palette}
    onOpenChangeComplete={(isOpen) => {
        if (!isOpen) text = '';
    }}
>
    <Dialog.Portal>
        <Dialog.Overlay
            class="fixed inset-0 z-50 bg-black/45 data-open:animate-in data-open:fade-in-0"
        />
        <Dialog.Content
            class="fixed top-[12vh] left-1/2 z-50 w-[min(36rem,calc(100vw-1.5rem))] -translate-x-1/2 overflow-hidden rounded-xl border bg-popover text-popover-foreground shadow-2xl"
        >
            <Dialog.Title class="sr-only">{t.palette.title}</Dialog.Title>
            <Dialog.Description class="sr-only">{t.palette.description}</Dialog.Description>
            <Command.Root shouldFilter={false} label={t.palette.title}>
                <Command.Input
                    bind:value={text}
                    placeholder={t.palette.placeholder}
                    class="h-13 w-full border-b bg-transparent px-4 text-base outline-none placeholder:text-muted-foreground"
                />
                <Command.List class="max-h-[55vh] scrollbar-slim overflow-y-auto p-2">
                    {#if foundChats.length}
                        <Command.Group>
                            <Command.GroupHeading class={HEADING}>
                                {t.palette.chats}
                            </Command.GroupHeading>
                            <Command.GroupItems>
                                {#each foundChats as chat (chat.id)}
                                    <Command.Item
                                        value="chat-{chat.id}"
                                        onSelect={() => open(`/chats/${chat.id}`)}
                                        class={ITEM}
                                    >
                                        <Avatar
                                            id={chat.id}
                                            name={chatName(chat)}
                                            class="size-7 text-[0.625rem]"
                                        />
                                        <span class="truncate">{chatName(chat)}</span>
                                        <span
                                            class="ml-auto shrink-0 text-xs text-muted-foreground"
                                        >
                                            {t.kinds[chat.kind]}
                                        </span>
                                    </Command.Item>
                                {/each}
                            </Command.GroupItems>
                        </Command.Group>
                    {/if}
                    <Command.Group>
                        <Command.GroupHeading class={HEADING}>
                            {t.palette.pages}
                        </Command.GroupHeading>
                        <Command.GroupItems>
                            {#each foundPages as { href, label, icon: Icon } (href)}
                                <Command.Item
                                    value="page-{href}"
                                    onSelect={() => open(href)}
                                    class={ITEM}
                                >
                                    <Icon class="mx-1.5 size-4 text-muted-foreground" />
                                    {label}
                                </Command.Item>
                            {/each}
                            {#if text.trim()}
                                <Command.Item
                                    value="search"
                                    onSelect={() =>
                                        open(`/search?q=${encodeURIComponent(text.trim())}`)}
                                    class={ITEM}
                                >
                                    <Search class="mx-1.5 size-4 shrink-0 text-muted-foreground" />
                                    <span class="truncate">{t.palette.searchFor(text.trim())}</span>
                                </Command.Item>
                            {/if}
                        </Command.GroupItems>
                    </Command.Group>
                </Command.List>
            </Command.Root>
        </Dialog.Content>
    </Dialog.Portal>
</Dialog.Root>
