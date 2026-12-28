<script lang="ts">
    import '../app.css';
    import { afterNavigate, goto } from '$app/navigation';
    import { navigating, page } from '$app/state';
    import { onMount, type Snippet } from 'svelte';
    import { Toaster } from 'svelte-sonner';
    import CommandPalette from '#lib/components/shell/CommandPalette.svelte';
    import Sidebar from '#lib/components/shell/Sidebar.svelte';
    import * as Sheet from '#lib/components/ui/sheet/index.ts';
    import * as Tooltip from '#lib/components/ui/tooltip/index.ts';
    import { t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import { shell } from '#lib/state/shell.svelte.ts';
    import { theme } from '#lib/state/theme.svelte.ts';
    import type { LayoutProps } from './$types';

    let { data, children }: LayoutProps & { children: Snippet } = $props();

    /** Without a catalog there is nothing to navigate to. */
    const setup = $derived(page.route.id === '/setup');

    onMount(() => {
        shell.restore();
        return theme.start();
    });

    afterNavigate(() => {
        shell.drawer = false;
    });

    function onkeydown(event: KeyboardEvent) {
        if (setup) return;
        if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
            event.preventDefault();
            shell.palette = !shell.palette;
            return;
        }
        const typing = (event.target as HTMLElement).closest(
            'input, textarea, select, [contenteditable], [role=dialog]',
        );
        if (event.key !== '/' || typing || event.metaKey || event.ctrlKey || event.altKey) return;
        event.preventDefault();
        const field = document.querySelector<HTMLInputElement>('[data-search-field]');
        if (field) field.focus();
        else void goto(link(page.params.chat ? `/search?chat=${page.params.chat}` : '/search'));
    }
</script>

<svelte:window {onkeydown} />

<Tooltip.Provider delayDuration={400}>
    <a
        href="#content"
        class="fixed top-2 left-2 z-50 -translate-y-20 rounded-lg bg-primary px-4 py-2 text-primary-foreground focus:translate-y-0"
    >
        {t.nav.skip}
    </a>
    {#if navigating.to}
        <div
            class="fixed inset-x-0 top-0 z-50 h-0.5 animate-in bg-primary duration-700 fade-in-0"
            role="progressbar"
            aria-label={t.nav.loading}
        ></div>
    {/if}
    <div class="flex h-dvh overflow-hidden">
        {#if !shell.collapsed && !setup}
            <aside class="hidden w-88 shrink-0 border-r lg:block">
                <Sidebar chats={data.chats} />
            </aside>
        {/if}
        <main id="content" tabindex="-1" class="flex min-w-0 flex-1 flex-col outline-none">
            {@render children()}
        </main>
    </div>
    {#if !setup}
        <Sheet.Root bind:open={shell.drawer}>
            <Sheet.Content
                side="left"
                showCloseButton={false}
                class="w-[min(22rem,calc(100vw-3rem))]! max-w-none! gap-0 p-0"
            >
                <Sheet.Title class="sr-only">{t.nav.chats}</Sheet.Title>
                <Sheet.Description class="sr-only">{t.nav.toggleSidebar}</Sheet.Description>
                <Sidebar chats={data.chats} />
            </Sheet.Content>
        </Sheet.Root>
        <CommandPalette chats={data.chats} />
    {/if}
</Tooltip.Provider>
<Toaster
    theme={theme.current ?? 'system'}
    position="bottom-center"
    containerAriaLabel={t.notifications}
/>
