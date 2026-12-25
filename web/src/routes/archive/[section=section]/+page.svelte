<script lang="ts">
    import { goto } from '$app/navigation';
    import { query } from '#lib/api.ts';
    import Empty from '#lib/components/common/Empty.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { number, shortDate, t } from '#lib/i18n/index.ts';
    import type { ArchiveEntry } from '#lib/types/api.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();
    const { section, filter, list } = $derived(data);
    const title = $derived(t.archive.sections[section]);

    let field = $state<HTMLInputElement>();
    let timer: ReturnType<typeof setTimeout> | undefined;

    const address = (text: string, group?: string, page = 1, old = filter.old) =>
        `/archive/${section}${query({ q: text, group, old: old ? 1 : null, page: page > 1 ? page : null })}`;

    /** The address is the state of this page. */
    function search() {
        clearTimeout(timer);
        void goto(address(field?.value ?? '', filter.group), { replace: true, reset: false });
    }

    function typed() {
        clearTimeout(timer);
        timer = setTimeout(search, 250);
    }

    $effect(() => {
        void section; // a search that is still waiting belongs to the section before
        return () => clearTimeout(timer);
    });

    /** Albums have a title, the others a word of VK. */
    const groupTitle = (group: { id: string; title: string }) =>
        group.title === group.id ? (t.archive.groups[group.id] ?? group.id) : group.title;

    function heading(entry: ArchiveEntry): string {
        if (entry.title) return entry.title;
        if (entry.hidden) return t.archive.otherField;
        if (entry.text || !entry.link) return '';
        return entry.link.replace(/^https?:\/\/(?:www\.)?/, '');
    }

    const rows = $derived(list.entries.map((entry) => ({ entry, name: heading(entry) })));

    const LINK = 'font-medium text-primary hover:underline';
    const STEP = `flex h-11 items-center rounded-lg px-3 ${LINK}`;
    const CHIP =
        'flex min-h-11 max-w-full items-center gap-1.5 rounded-lg px-2 text-sm text-muted-foreground hover:text-foreground aria-[current=page]:font-semibold aria-[current=page]:text-primary md:min-h-9';
</script>

<svelte:head><title>{title}</title></svelte:head>

<PageHeader>
    <div class="min-w-0">
        <h1 class="truncate leading-tight font-semibold">{title}</h1>
        <a href="/archive" class="text-xs text-muted-foreground hover:underline">
            {t.archive.title}
        </a>
    </div>
</PageHeader>
<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto">
    <div class="max-w-3xl px-4 py-4 md:px-8">
        <form
            role="search"
            onsubmit={(event) => {
                event.preventDefault();
                search();
            }}
        >
            <input
                bind:this={field}
                type="search"
                value={filter.text}
                oninput={typed}
                maxlength="200"
                placeholder={t.archive.find}
                aria-label={t.archive.find}
                autocomplete="off"
                data-search-field
                class="h-11 w-full rounded-lg border border-input bg-background px-3 text-sm placeholder:text-muted-foreground"
            />
        </form>
        {#if list.groups.length > 1}
            <nav aria-label={t.archive.kinds} class="-mx-2 flex flex-wrap pt-2">
                <a
                    href={address(filter.text)}
                    aria-current={filter.group === undefined ? 'page' : undefined}
                    class={CHIP}
                >
                    {t.archive.all}
                </a>
                {#each list.groups as group (group.id)}
                    <a
                        href={address(filter.text, group.id)}
                        aria-current={filter.group === group.id ? 'page' : undefined}
                        class={CHIP}
                    >
                        <span class="truncate">{groupTitle(group)}</span>
                        <span class="figures text-xs">{number(group.entries)}</span>
                    </a>
                {/each}
            </nav>
        {/if}
        <p class="pt-3 text-sm text-muted-foreground" role="status">
            {t.archive.count(list.total)}
        </p>
        {#if filter.old}
            <p class="text-sm text-muted-foreground">
                {t.people.notCurrent}.
                <a href={address(filter.text, undefined, 1, false)} class={LINK}>
                    {t.archive.backToNewest}
                </a>
            </p>
        {:else if list.old}
            <p class="text-sm">
                <a href={address(filter.text, undefined, 1, true)} class={LINK}>
                    {t.archive.old(list.old)}
                </a>
            </p>
        {/if}
        {#if list.entries.length}
            <ul class="mt-1 divide-y text-sm" data-testid="entries">
                {#each rows as { entry, name } (entry.id)}
                    <li class="flex items-baseline gap-4 py-2.5">
                        <div class="min-w-0 flex-1 wrap-anywhere">
                            {#if name}
                                <p class={section === 'profile' ? 'text-muted-foreground' : ''}>
                                    {#if entry.person !== null}
                                        <a href="/people/{entry.person}" class={LINK}>{name}</a>
                                    {:else if entry.link}
                                        <a
                                            href={entry.link}
                                            target="_blank"
                                            rel="noopener noreferrer external"
                                            class={LINK}
                                        >
                                            {name}
                                        </a>
                                    {:else}{name}{/if}
                                </p>
                            {/if}
                            {#if entry.hidden}
                                <p class="text-muted-foreground italic">{t.archive.hidden}</p>
                            {:else if entry.text === null}
                                <p class="text-muted-foreground italic">{t.people.textLeftOut}</p>
                            {:else if entry.text}
                                <p class="whitespace-pre-line">{entry.text}</p>
                            {/if}
                            {#if entry.extra}
                                <p class="text-muted-foreground">{entry.extra}</p>
                            {/if}
                            {#each entry.attachments as attachment, i (i)}
                                <p>
                                    {#if attachment.link}
                                        <a
                                            href={attachment.link}
                                            target="_blank"
                                            rel="noopener noreferrer external"
                                            class={LINK}
                                        >
                                            {attachment.title || t.media.openExternal}
                                        </a>
                                    {:else}{attachment.title}{/if}
                                </p>
                            {/each}
                            {#if entry.link && entry.text}
                                <a
                                    href={entry.link}
                                    target="_blank"
                                    rel="noopener noreferrer external"
                                    class="text-xs {LINK}"
                                >
                                    {t.media.openOriginal}
                                </a>
                            {/if}
                        </div>
                        {#if entry.date}
                            <time
                                datetime={entry.date}
                                class="shrink-0 text-xs text-muted-foreground"
                            >
                                {shortDate(entry.date)}
                            </time>
                        {/if}
                    </li>
                {/each}
            </ul>
        {:else}
            <Empty title={t.archive.none} />
        {/if}
        {#if list.pages > 1}
            <nav aria-label={t.people.pages} class="flex items-center gap-2 pt-3 text-sm">
                {#if list.page > 1}
                    <a
                        href={address(
                            filter.text,
                            filter.group,
                            Math.min(list.page - 1, list.pages),
                        )}
                        class={STEP}
                    >
                        {t.media.previous}
                    </a>
                {/if}
                <span class="text-muted-foreground">{t.people.pageOf(list.page, list.pages)}</span>
                {#if list.page < list.pages}
                    <a href={address(filter.text, filter.group, list.page + 1)} class={STEP}>
                        {t.media.next}
                    </a>
                {/if}
            </nav>
        {/if}
    </div>
</div>
