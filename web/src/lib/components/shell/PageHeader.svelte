<script lang="ts">
    import type { Snippet } from 'svelte';
    import PanelLeft from '@lucide/svelte/icons/panel-left';
    import IconButton from '#lib/components/common/IconButton.svelte';
    import { t } from '#lib/i18n/index.ts';
    import { shell } from '#lib/state/shell.svelte.ts';
    import ThemeToggle from './ThemeToggle.svelte';

    interface Props {
        children: Snippet;
        /** Tabs and tools; they get a row of their own on phones. */
        tools?: Snippet;
    }
    let { children, tools }: Props = $props();
</script>

<header
    class="z-20 flex shrink-0 flex-wrap items-center gap-x-1 border-b bg-background px-1 md:min-h-15 md:pr-2"
>
    <IconButton
        label={t.nav.toggleSidebar}
        icon={PanelLeft}
        onclick={() => shell.toggle()}
        testid="sidebar-toggle"
    />
    <div class="flex h-14 min-w-0 flex-1 items-center gap-3 pl-1">{@render children()}</div>
    {#if tools}
        <div
            class="order-last -mx-1 flex min-h-12 w-[calc(100%+0.5rem)] items-center gap-1 border-t px-1 md:order-none md:mx-0 md:w-auto md:max-w-full md:border-0 md:px-0"
        >
            {@render tools()}
        </div>
    {/if}
    <ThemeToggle />
</header>
