<script lang="ts">
    import { untrack } from 'svelte';
    import { toast } from 'svelte-sonner';
    import { api, messageHref } from '#lib/api.ts';
    import Avatar from '#lib/components/common/Avatar.svelte';
    import Sentinel from '#lib/components/common/Sentinel.svelte';
    import { chatName, number, shortDate, t } from '#lib/i18n/index.ts';
    import type { SearchPage } from '#lib/types/api.ts';

    interface Props {
        initial: SearchPage;
        params: Record<string, string | number | undefined>;
        /** Limits the search to a chat. Missing if it already is. */
        onchat?: (chat: number) => void;
    }
    let { initial, params, onchat }: Props = $props();

    let hits = $state.raw(untrack(() => initial.hits));
    let next = $state(untrack(() => initial.next));
    let failed = $state(false);
    let loading = false;

    async function load() {
        if (loading || next === null) return;
        loading = true;
        failed = false;
        try {
            const page = await api.search({ ...params, cursor: next });
            hits = [...hits, ...page.hits];
            next = page.next;
        } catch (error) {
            failed = true;
            toast.error(t.search.failed, { description: (error as Error).message });
        } finally {
            loading = false;
        }
    }
</script>

<div class="@container px-2 py-3 md:px-6">
    <p class="px-2 text-sm text-muted-foreground" role="status">
        {t.search.results(initial.total)}
    </p>
    {#if onchat && initial.chats.length > 1}
        <div class="flex flex-wrap items-center gap-x-1 px-2 pt-1 text-sm">
            <span class="mr-1 text-muted-foreground">{t.search.inChats}</span>
            {#each initial.chats.slice(0, 5) as chat (chat.id)}
                <button
                    type="button"
                    onclick={() => onchat(chat.id)}
                    class="flex min-h-9 max-w-56 items-baseline gap-1.5 rounded-md px-2 py-1.5 hover:bg-accent"
                >
                    <span class="truncate">{chatName(chat)}</span>
                    <span class="figures text-xs text-muted-foreground">{number(chat.count)}</span>
                </button>
            {/each}
        </div>
    {/if}
    <ol class="mt-2 grid grid-cols-1 gap-x-12 @6xl:grid-cols-2">
        {#each hits as { chat, message, snippet } (`${chat.id}/${message.id}`)}
            <li class="[contain-intrinsic-size:auto_4.5rem] [content-visibility:auto]">
                <a
                    href={messageHref(chat.id, message.id)}
                    data-testid="search-hit"
                    class="flex gap-3 rounded-lg px-2 py-2.5 hover:bg-accent/60 focus-visible:-outline-offset-2"
                >
                    <Avatar id={chat.id} name={chatName(chat)} class="mt-0.5 size-9 text-xs" />
                    <span class="min-w-0 flex-1">
                        <span class="flex items-baseline gap-2 text-sm">
                            <span class="truncate font-medium">{chatName(chat)}</span>
                            {#if message.own || chat.kind !== 'dm'}
                                <span class="truncate text-muted-foreground">
                                    {message.own ? t.you : message.sender}
                                </span>
                            {/if}
                            <span class="ml-auto shrink-0 text-xs text-muted-foreground">
                                {message.date ? shortDate(message.date) : ''}
                            </span>
                        </span>
                        <span class="line-clamp-2 wrap-anywhere">
                            {#each snippet as part, i (i)}{#if part.match}<mark>
                                        {part.text}
                                    </mark>{:else}{part.text}{/if}{/each}
                        </span>
                    </span>
                </a>
            </li>
        {/each}
    </ol>
    {#if failed}
        <button
            type="button"
            onclick={load}
            class="m-2 min-h-11 rounded-lg px-3 font-medium text-primary hover:bg-accent"
        >
            {t.search.failed}. {t.chat.retry}
        </button>
    {:else if next !== null}
        <Sentinel onvisible={load} version={hits.length} />
        <p class="px-2 py-4 text-sm text-muted-foreground">{t.search.more}</p>
    {/if}
</div>
