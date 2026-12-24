<!-- The media of a chat, newest first, by month. -->
<script lang="ts">
    import { untrack } from 'svelte';
    import { toast } from 'svelte-sonner';
    import { api, messageHref } from '#lib/api.ts';
    import Empty from '#lib/components/common/Empty.svelte';
    import Sentinel from '#lib/components/common/Sentinel.svelte';
    import DocumentCard from '#lib/components/media/DocumentCard.svelte';
    import Thumb from '#lib/components/media/Thumb.svelte';
    import VoicePlayer from '#lib/components/media/VoicePlayer.svelte';
    import { fullDate, monthName, monthRange, t } from '#lib/i18n/index.ts';
    import type { MediaKind, MediaPage } from '#lib/types/api.ts';
    import { groupByMonth } from '#lib/utils/months.ts';

    interface Props {
        chat: number;
        kinds: MediaKind[];
        initial: MediaPage;
        viewHref: (id: number) => string;
        onview: (id: number, event: MouseEvent) => void;
    }
    let { chat, kinds, initial, viewHref, onview }: Props = $props();

    let items = $state.raw(untrack(() => initial.items));
    let more = $state(untrack(() => initial.older));
    let loading = $state(false);
    let failed = $state(false);

    const groups = $derived(groupByMonth(items, (item) => item.message.date));

    async function load() {
        if (loading || !more) return;
        loading = true;
        failed = false;
        try {
            const page = await api.media(chat, kinds, { before: items.at(-1)!.id });
            items = [...items, ...page.items];
            more = page.older;
        } catch (error) {
            failed = true;
            toast.error(t.media.loadFailed, { description: (error as Error).message });
        } finally {
            loading = false;
        }
    }
</script>

{#each groups as { from, to, items } (to)}
    <!-- The browser skips the layout of groups that are far away. -->
    <section class="[contain-intrinsic-size:auto_40rem] [content-visibility:auto]">
        <h2 class="px-3 pt-5 pb-2 text-sm font-semibold md:px-5">
            {!to ? t.media.undated : from === to ? monthName(to) : monthRange(from, to)}
        </h2>
        {#if kinds.includes('photo') || kinds.includes('video')}
            <div
                class="grid grid-cols-[repeat(auto-fill,minmax(6.5rem,1fr))] gap-0.5 md:grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] md:px-5"
            >
                {#each items as item (item.id)}
                    <a
                        href={viewHref(item.id)}
                        onclick={(event) => onview(item.id, event)}
                        aria-label={t.media.open(
                            t.categories[item.file.kind === 'video' ? 'video' : 'photo'],
                            item.message.date ? fullDate(item.message.date) : '',
                        )}
                        data-testid="gallery-item"
                        class="relative aspect-square overflow-hidden focus-visible:-outline-offset-2"
                    >
                        <Thumb file={item.file} />
                    </a>
                {/each}
            </div>
        {:else}
            <ul class="grid gap-x-8 px-3 md:px-5 lg:grid-cols-2">
                {#each items as item (item.id)}
                    <li class="flex flex-wrap items-center justify-between gap-x-4 border-t py-2">
                        {#if item.file.kind === 'audio'}
                            <VoicePlayer file={item.file} />
                        {:else}
                            <DocumentCard file={item.file} />
                        {/if}
                        <a
                            href={messageHref(chat, item.message.id)}
                            class="min-w-0 rounded text-sm hover:underline"
                        >
                            <span class="block truncate">
                                {item.message.own
                                    ? t.you
                                    : (item.message.sender ?? t.unknownSender)}
                            </span>
                            <span class="text-xs text-muted-foreground">
                                {item.message.date ? fullDate(item.message.date) : ''}
                            </span>
                        </a>
                    </li>
                {/each}
            </ul>
        {/if}
    </section>
{:else}
    <Empty title={t.media.empty} />
{/each}
{#if failed}
    <button
        type="button"
        onclick={load}
        class="m-4 min-h-11 rounded-lg px-3 font-medium text-primary hover:bg-accent"
    >
        {t.media.loadFailed}. {t.chat.retry}
    </button>
{:else if more}
    <Sentinel onvisible={load} version={items.length} />
{/if}
<div class="h-8"></div>
