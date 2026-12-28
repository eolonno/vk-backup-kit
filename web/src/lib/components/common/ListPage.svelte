<!--
    A list with a search and pages. The address is its state: every change goes through it.
-->
<script lang="ts">
    import { afterNavigate, beforeNavigate, goto, onNavigate } from '$app/navigation';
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
    let field = $state<HTMLInputElement>();
    let timer: ReturnType<typeof setTimeout> | undefined;
    /** Where the newest search leads while it runs. An older one that ends must not touch it. */
    let own: { href: string } | undefined;
    /** Whether the field had the focus just before SvelteKit took it away. */
    let held = false;
    /** The text at the last click. SvelteKit follows a link only a moment later. */
    let atClick = '';
    /** Letters typed in that moment, which the link does not have. */
    let late = false;

    const isOwn = (url: URL | undefined) => own !== undefined && url?.href === own.href;

    function stop() {
        clearTimeout(timer);
        timer = undefined;
    }

    async function search() {
        stop();
        // Another filter is on its way, and this address would still have the one before.
        if (navigating.to && !isOwn(navigating.to.url)) return typed();
        // An object, because an older search can have the same address.
        const mine = { href: new URL(address(text), location.href).href };
        own = mine;
        await goto(mine.href, { replace: true, reset: false });
        if (own === mine) own = undefined;
    }

    function typed() {
        stop();
        timer = setTimeout(search, 250);
    }

    beforeNavigate(({ from, to, type }) => {
        if (isOwn(to?.url)) return;
        late =
            type === 'link' &&
            timer !== undefined &&
            text !== atClick &&
            from?.url.pathname === to?.url.pathname;
        own = undefined;
        stop();
    });

    onNavigate(() => {
        held = field !== undefined && document.activeElement === field;
    });

    afterNavigate(({ from, to, type }) => {
        if (isOwn(to?.url) || type === 'enter') return;
        const typing = timer !== undefined;
        // Someone can go back while the link still loads. Then the letters are not wanted.
        if (late && type === 'link') typed();
        else if (!typing) text = shown;
        late = false;
        box?.scrollTo(0, 0);
        const turned =
            from?.url.pathname === to?.url.pathname &&
            from?.url.searchParams.get('page') !== to?.url.searchParams.get('page');
        // Without the focus the next letters would be lost. Someone who has left is not called back.
        if (held) field?.focus({ preventScroll: true });
        else if (turned) box?.focus();
    });

    $effect(() => stop);

    /** Another page of what is shown, or the first one of a search that has not begun yet. */
    const turn = (to: number) => address(text, text === shown ? to : 1);

    const STEP = 'flex h-11 items-center rounded-lg px-3 font-medium text-primary hover:underline';
</script>

<svelte:window onclickcapture={() => (atClick = text)} />

<div
    bind:this={box}
    tabindex="-1"
    data-testid="list"
    class="min-h-0 flex-1 scrollbar-slim overflow-y-auto outline-none"
>
    <div class="page-body py-4 md:py-6">
        <form
            role="search"
            class="max-w-2xl"
            onsubmit={(event) => {
                event.preventDefault();
                void search();
            }}
        >
            <input
                bind:this={field}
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
                    <a href={turn(page - 1)} class={STEP}>{t.media.previous}</a>
                {/if}
                <span class="text-muted-foreground">{t.people.pageOf(page, pages)}</span>
                {#if page < pages}
                    <a href={turn(page + 1)} class={STEP}>{t.media.next}</a>
                {/if}
            </nav>
        {/if}
    </div>
</div>
