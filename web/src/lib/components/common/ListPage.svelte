<!--
    A list with a search and pages. The address is its state: every change goes through it.
-->
<script lang="ts">
    import { afterNavigate, beforeNavigate, goto } from '$app/navigation';
    import { navigating } from '$app/state';
    import type { Snippet } from 'svelte';
    import { t } from '#lib/i18n/index.ts';

    interface Props {
        /** What is in the field, also before the search begins. Use it in links to other filters. */
        text: string;
        /** The search that is shown. */
        shown: string;
        /** The other filters of the address, which a search keeps. */
        filters: Record<string, string | null | undefined>;
        address: (text: string, page?: number) => string;
        label: string;
        page: number;
        pages: number;
        children: Snippet;
    }
    let {
        text = $bindable(),
        shown,
        filters,
        address,
        label,
        page,
        pages,
        children,
    }: Props = $props();

    let box = $state<HTMLElement>();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let searching = false;

    function stop() {
        clearTimeout(timer);
        timer = undefined;
    }

    async function search() {
        stop();
        // Another filter is on its way, and this address would still have the one before.
        if (navigating.to && !searching) return typed();
        searching = true;
        await goto(address(text), { replace: true, reset: false });
        searching = false;
    }

    function typed() {
        stop();
        timer = setTimeout(search, 250);
    }

    beforeNavigate(() => {
        if (!searching) stop();
    });

    afterNavigate(({ from, to, type }) => {
        if (searching || type === 'enter') return;
        if (timer === undefined) text = shown;
        box?.scrollTo(0, 0);
        const turned =
            from?.url.pathname === to?.url.pathname &&
            from?.url.searchParams.get('page') !== to?.url.searchParams.get('page');
        if (turned) box?.focus();
    });

    $effect(() => stop);

    const STEP = 'flex h-11 items-center rounded-lg px-3 font-medium text-primary hover:underline';
</script>

<div
    bind:this={box}
    tabindex="-1"
    data-testid="list"
    class="min-h-0 flex-1 scrollbar-slim overflow-y-auto outline-none"
>
    <div class="max-w-3xl px-4 py-4 md:px-8">
        <form
            role="search"
            onsubmit={(event) => {
                event.preventDefault();
                void search();
            }}
        >
            <input
                type="search"
                name="q"
                bind:value={text}
                oninput={typed}
                maxlength="200"
                placeholder={label}
                aria-label={label}
                autocomplete="off"
                data-search-field
                class="h-11 w-full rounded-lg border border-input bg-background px-3 text-sm placeholder:text-muted-foreground"
            />
            {#each Object.entries(filters) as [name, value] (name)}
                {#if value}<input type="hidden" {name} {value} />{/if}
            {/each}
        </form>
        {@render children()}
        {#if pages > 1}
            <nav aria-label={t.people.pages} class="flex items-center gap-2 pt-3 text-sm">
                {#if page > 1}
                    <a href={address(shown, page - 1)} class={STEP}>{t.media.previous}</a>
                {/if}
                <span class="text-muted-foreground">{t.people.pageOf(page, pages)}</span>
                {#if page < pages}
                    <a href={address(shown, page + 1)} class={STEP}>{t.media.next}</a>
                {/if}
            </nav>
        {/if}
    </div>
</div>
