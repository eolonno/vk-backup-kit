<script lang="ts">
    import Search from '@lucide/svelte/icons/search';
    import Calendar from '#lib/components/charts/Calendar.svelte';
    import ChatRow from '#lib/components/shell/ChatRow.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { longDate, t } from '#lib/i18n/index.ts';
    import { shell } from '#lib/state/shell.svelte.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();

    const summary = $derived(
        [
            t.chats.messages(data.totals.messages),
            t.chats.files(data.totals.files),
            data.range && t.home.range(longDate(data.range.from), longDate(data.range.to)),
        ]
            .filter(Boolean)
            .join(', '),
    );
</script>

<svelte:head><title>{t.app}</title></svelte:head>

<PageHeader><h1 class="font-semibold">{t.app}</h1></PageHeader>
<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto">
    <div class="flex max-w-5xl flex-col gap-10 px-4 py-6 md:px-8 md:py-8">
        <div>
            <form action="/search" role="search" class="relative max-w-2xl">
                <Search
                    class="pointer-events-none absolute top-1/2 left-3.5 size-5 -translate-y-1/2 text-muted-foreground"
                />
                <input
                    type="search"
                    name="q"
                    data-search-field
                    maxlength="200"
                    autocomplete="off"
                    placeholder={t.home.searchPlaceholder}
                    aria-label={t.home.searchPlaceholder}
                    class="h-12 w-full rounded-xl border border-input bg-card pr-4 pl-11 text-base placeholder:text-muted-foreground"
                />
                <kbd
                    class="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 rounded border px-1.5 font-mono text-xs text-muted-foreground max-md:hidden"
                >
                    /
                </kbd>
            </form>
            <p class="mt-3 text-sm text-muted-foreground">{summary}</p>
        </div>
        {#if data.activity}<Calendar activity={data.activity} />{/if}
        <!-- The sidebar already shows them next to this page. -->
        <section class={[!shell.collapsed && 'lg:hidden']}>
            <h2 class="mb-2 text-base font-semibold">{t.home.recent}</h2>
            <div class="-mx-4 grid gap-x-4 md:grid-cols-2">
                {#each data.chats.slice(0, 8) as chat (chat.id)}
                    <ChatRow {chat} active={false} />
                {/each}
            </div>
        </section>
    </div>
</div>
