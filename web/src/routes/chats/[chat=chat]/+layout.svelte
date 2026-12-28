<script lang="ts">
    import { goto } from '$app/navigation';
    import { page } from '$app/state';
    import CalendarSearch from '@lucide/svelte/icons/calendar-search';
    import Search from '@lucide/svelte/icons/search';
    import { Popover } from 'bits-ui';
    import type { Snippet } from 'svelte';
    import Avatar from '#lib/components/common/Avatar.svelte';
    import IconButton from '#lib/components/common/IconButton.svelte';
    import Tabs from '#lib/components/common/Tabs.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { Button } from '#lib/components/ui/button/index.ts';
    import { chatName, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { LayoutProps } from './$types';

    let { data, children }: LayoutProps & { children: Snippet } = $props();

    const chat = $derived(data.chat);
    const base = $derived(link(`/chats/${chat.id}`));
    const route = $derived(page.route.id);

    let picking = $state(false);
    let day = $state('');

    function jump(event: SubmitEvent) {
        event.preventDefault();
        picking = false;
        void goto(`${base}?date=${day || chat.lastDate}`);
    }
</script>

<svelte:head><title>{chatName(chat)}</title></svelte:head>

<PageHeader>
    <Avatar id={chat.id} name={chatName(chat)} class="size-9 text-xs" />
    <div class="min-w-0">
        <h1 class="truncate leading-tight font-semibold">
            {#if chat.kind === 'dm' || chat.kind === 'community'}
                <a href={link(`/people/${chat.id}`)} class="hover:underline">{chatName(chat)}</a>
            {:else}
                {chatName(chat)}
            {/if}
        </h1>
        <p class="truncate text-xs text-muted-foreground">
            {t.kinds[chat.kind]}, {t.chats.messages(chat.messages)}
        </p>
    </div>
    {#snippet tools()}
        <Tabs
            label={t.chat.tabs}
            items={[
                { href: base, label: t.chat.messages, active: route === '/chats/[chat=chat]' },
                {
                    href: `${base}/media`,
                    label: t.chat.media,
                    active: route === '/chats/[chat=chat]/media',
                },
                {
                    href: `${base}/stats`,
                    label: t.chat.stats,
                    active: route === '/chats/[chat=chat]/stats/[[feature=slug]]',
                },
            ]}
        />
        <span class="flex-1"></span>
        {#if chat.lastDate}
            <Popover.Root bind:open={picking}>
                <Popover.Trigger
                    aria-label={t.chat.jumpToDate}
                    title={t.chat.jumpToDate}
                    class="inline-grid size-11 place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground"
                >
                    <CalendarSearch class="size-[1.15rem]" />
                </Popover.Trigger>
                <Popover.Portal>
                    <Popover.Content
                        align="end"
                        sideOffset={4}
                        class="z-40 rounded-lg border bg-popover p-3 shadow-lg"
                    >
                        <form onsubmit={jump}>
                            <label class="block text-sm font-medium" for="jump-date">
                                {t.chat.jumpToDate}
                            </label>
                            <div class="mt-2 flex gap-2">
                                <input
                                    id="jump-date"
                                    type="date"
                                    bind:value={day}
                                    min={chat.firstDate}
                                    max={chat.lastDate}
                                    class="h-10 rounded-lg border border-input bg-background px-2 text-sm"
                                />
                                <Button type="submit" class="h-10 px-4">{t.chat.go}</Button>
                            </div>
                        </form>
                    </Popover.Content>
                </Popover.Portal>
            </Popover.Root>
        {/if}
        <IconButton
            label={t.chat.searchHere}
            icon={Search}
            href={link(`/search?chat=${chat.id}`)}
        />
    {/snippet}
</PageHeader>
{@render children()}
