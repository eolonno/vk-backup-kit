<!--
    The messages of a chat. Only what is near the visible part is in the document; more is
    loaded in both directions while scrolling.
-->
<script lang="ts">
    import { goto } from '$app/navigation';
    import { onMount, tick, untrack } from 'svelte';
    import ArrowDown from '@lucide/svelte/icons/arrow-down';
    import { toast } from 'svelte-sonner';
    import { Virtualizer } from 'virtua/svelte';
    import { api, messageHref } from '#lib/api.ts';
    import Empty from '#lib/components/common/Empty.svelte';
    import { longDate, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { Chat, MessagePage } from '#lib/types/api.ts';
    import { toRows, type MessageRowModel } from '#lib/utils/conversation.ts';
    import MessageRow from './MessageRow.svelte';

    interface Props {
        chat: Chat;
        /** The first page. The parent creates a new component for another one. */
        initial: MessagePage;
        /** Marks the target, for links to a message. */
        highlight: boolean;
        viewHref: (id: number) => string;
        onview: (id: number, event: MouseEvent) => void;
    }
    let { chat, initial, highlight, viewHref, onview }: Props = $props();

    /** Load more when this many pixels are left. */
    const NEAR = 1500;
    const first = untrack(() => initial);

    let messages = $state.raw(first.messages);
    const more = $state({ older: first.older, newer: first.newer });
    const failed = $state({ older: false, newer: false });
    let anchor = $state(untrack(() => (highlight ? first.target : null)));
    let loading = $state<'older' | 'newer' | null>(null);
    /** True while the last change added messages at the beginning. */
    let shift = $state(false);
    let ready = $state(false);
    /** The list holds its place for 150 ms after a jump; scrolling earlier would be undone. */
    let steady = $state(false);
    let atEnd = $state(true);
    let topDay = $state<string | null>(null);

    let list = $state<Virtualizer<MessageRowModel>>();
    const rows = $derived(toRows(messages, chat.kind));
    const abort = new AbortController();
    const frame = () => new Promise(requestAnimationFrame);

    async function load(direction: 'older' | 'newer') {
        if (loading || !more[direction]) return;
        loading = direction;
        failed[direction] = false;
        const older = direction === 'older';
        const edge = (older ? messages[0] : messages.at(-1))!.id;
        try {
            const cursor = older ? { before: edge } : { after: edge };
            const page = await api.messages(chat.id, cursor, abort.signal);
            shift = older;
            messages = older ? [...page.messages, ...messages] : [...messages, ...page.messages];
            more[direction] = page[direction];
            await tick();
            requestAnimationFrame(update);
        } catch (error) {
            if (abort.signal.aborted) return;
            failed[direction] = true;
            toast.error(t.chat.loadFailed, { description: (error as Error).message });
        } finally {
            loading = null;
        }
    }

    function update() {
        if (!list || !ready || abort.signal.aborted) return;
        const offset = list.getScrollOffset();
        const below = list.getScrollSize() - offset - list.getViewportSize();
        atEnd = below < 200 && !more.newer;
        topDay = rows[list.findItemIndex(offset + 8)]?.message.date ?? null;
        if (offset < NEAR && !failed.older) void load('older');
        if (below < NEAR && !failed.newer) void load('newer');
    }

    async function settle() {
        const index = messages.findIndex((message) => message.id === first.target);
        await tick();
        await frame();
        // Twice, because the first time brings rows on the screen whose height was a guess.
        for (let i = 0; i < 2; i++) {
            if (index >= 0) list?.scrollToIndex(index, { align: highlight ? 'center' : 'start' });
            else list?.scrollToIndex(messages.length - 1, { align: 'end' });
            await frame();
        }
        ready = true;
        update();
        setTimeout(() => (steady = true), 200);
    }

    onMount(() => {
        if (messages.length) void settle();
        return () => abort.abort();
    });

    async function copyLink(id: string, event: MouseEvent) {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
        event.preventDefault();
        const href = messageHref(chat.id, id);
        await goto(href, { shallow: true, replace: true });
        anchor = id;
        try {
            await navigator.clipboard.writeText(new URL(href, location.href).href);
            toast.success(t.chat.linkCopied);
        } catch {
            // The clipboard needs HTTPS. The address bar has the link as well.
        }
    }

    function toEnd() {
        if (more.newer) void goto(link(`/chats/${chat.id}`));
        else list?.scrollToIndex(rows.length - 1, { align: 'end' });
    }
</script>

{#snippet retry(direction: 'older' | 'newer')}
    <button
        type="button"
        onclick={() => load(direction)}
        class="min-h-11 rounded-lg px-3 font-medium text-primary hover:bg-accent"
    >
        {t.chat.loadFailed}. {t.chat.retry}
    </button>
{/snippet}

{#if !messages.length}
    <Empty title={t.chat.empty} />
{:else}
    <div class="relative min-h-0 flex-1">
        {#if topDay}
            <div class="pointer-events-none absolute inset-x-0 top-2 z-10 flex justify-center">
                <time
                    datetime={topDay}
                    data-testid="current-day"
                    class="rounded-full border bg-popover px-3 py-1 text-xs font-medium shadow-sm"
                >
                    {longDate(topDay)}
                </time>
            </div>
        {/if}
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <div
            role="region"
            aria-label={t.chat.list}
            aria-busy={loading !== null || !steady}
            tabindex="0"
            data-testid="conversation"
            class={[
                'h-full scrollbar-slim overflow-y-auto overscroll-contain [overflow-anchor:none] focus-visible:-outline-offset-2',
                !ready && 'opacity-0',
            ]}
        >
            <Virtualizer
                bind:this={list}
                data={rows}
                getKey={(row) => row.message.id}
                {shift}
                bufferSize={600}
                onscroll={update}
            >
                {#snippet children(row, index)}
                    {#if index === 0}
                        <div
                            class="flex h-14 items-end justify-center text-sm text-muted-foreground"
                        >
                            {#if failed.older}
                                {@render retry('older')}
                            {:else}
                                {more.older ? t.chat.loading : t.chat.start}
                            {/if}
                        </div>
                    {/if}
                    <MessageRow
                        chat={chat.id}
                        {row}
                        anchored={row.message.id === anchor}
                        onlink={copyLink}
                        {viewHref}
                        {onview}
                    />
                    {#if index === rows.length - 1}
                        <div class="flex min-h-5 items-center justify-center text-sm">
                            {#if failed.newer}{@render retry('newer')}{/if}
                        </div>
                    {/if}
                {/snippet}
            </Virtualizer>
        </div>
        {#if !atEnd && ready}
            <button
                type="button"
                onclick={toEnd}
                aria-label={t.chat.latest}
                title={t.chat.latest}
                class="absolute right-4 bottom-4 grid size-11 place-items-center rounded-full border bg-popover shadow-md hover:bg-accent"
            >
                <ArrowDown class="size-5" />
            </button>
        {/if}
    </div>
{/if}
