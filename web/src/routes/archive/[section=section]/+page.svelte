<script lang="ts">
    import { untrack } from 'svelte';
    import ImageOff from '@lucide/svelte/icons/image-off';
    import { mediaUrl, query } from '#lib/api.ts';
    import Empty from '#lib/components/common/Empty.svelte';
    import ListPage from '#lib/components/common/ListPage.svelte';
    import Thumb from '#lib/components/media/Thumb.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { number, shortDate, t } from '#lib/i18n/index.ts';
    import type { ArchiveEntry } from '#lib/types/api.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();
    const { section, filter, list } = $derived(data);
    const title = $derived(t.archive.sections[section]);

    let text = $state(untrack(() => data.filter.text));

    const address = (text: string, group?: string, page = 1, old = filter.old) =>
        `/archive/${section}${query({ q: text, group, old: old ? 1 : null, page: page > 1 ? page : null })}`;

    /** Albums have a title, the others a word of VK. */
    const groupTitle = ({ id, title }: { id: string; title: string }) =>
        title === id && Object.hasOwn(t.archive.groups, id) ? t.archive.groups[id] : title;

    function heading(entry: ArchiveEntry): string {
        if (entry.title) return entry.title;
        if (entry.hidden) return t.archive.otherField;
        if (entry.text || !entry.link) return '';
        return entry.link.replace(/^https?:\/\/(?:www\.)?/, '');
    }

    const rows = $derived(list.entries.map((entry) => ({ entry, name: heading(entry) })));
    /** Then the names of all rows start at the same place. */
    const pictures = $derived(list.entries.some((entry) => entry.picture));

    /** Photos are there to be looked at, the other pictures only go with a text. */
    const tiles = $derived(section === 'photos');
    /** A long title would make the whole row of tiles as high as itself. */
    const LONG = 90;
    let opened = $state<number[]>([]);

    const LINK = 'font-medium text-primary hover:underline';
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
<ListPage
    bind:text
    shown={filter.text}
    filters={{ group: filter.group, old: filter.old ? '1' : null }}
    address={(text, page) => address(text, filter.group, page)}
    label={t.archive.find}
    page={list.page}
    pages={list.pages}
>
    {#if list.groups.length > 1}
        <nav
            aria-label={t.archive.kinds}
            class="-mx-2 mt-2 flex max-h-48 scrollbar-slim flex-wrap overflow-y-auto"
        >
            <a
                href={address(text)}
                aria-current={filter.group === undefined ? 'page' : undefined}
                class={CHIP}
            >
                {t.archive.all}
            </a>
            {#each list.groups as group (group.id)}
                <a
                    href={address(text, group.id)}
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
    {#if list.pending}
        <p class="text-sm text-muted-foreground">
            {t.archive.pending(list.pending)}.
            <a href="/backup" class={LINK}>{t.backup.title}</a>
        </p>
    {/if}
    {#if filter.old}
        <p class="text-sm text-muted-foreground">
            {t.people.notCurrent}.
            <a href={address(text, undefined, 1, false)} class={LINK}>
                {t.archive.backToNewest}
            </a>
        </p>
    {:else if list.old}
        <p class="text-sm">
            <a href={address(text, undefined, 1, true)} class={LINK}>
                {t.archive.old(list.old)}
            </a>
        </p>
    {/if}
    {#if list.entries.length}
        <ul
            class={[
                'mt-2 grid text-sm',
                tiles
                    ? 'grid-cols-[repeat(auto-fill,minmax(9rem,1fr))] gap-3 @4xl:grid-cols-[repeat(auto-fill,minmax(12rem,1fr))]'
                    : 'grid-cols-1 gap-x-10 @4xl:grid-cols-2 @7xl:grid-cols-3',
            ]}
            data-testid="entries"
        >
            {#each rows as { entry, name } (entry.id)}
                <li class={tiles ? 'flex flex-col gap-2' : 'flex gap-4 border-b py-2.5'}>
                    {#if entry.picture}
                        <a
                            href={mediaUrl(entry.picture)}
                            target="_blank"
                            rel="noopener"
                            aria-label={t.archive.openPicture(
                                [name, entry.date && shortDate(entry.date)]
                                    .filter(Boolean)
                                    .join(', '),
                            )}
                            class={[
                                'relative shrink-0 overflow-hidden rounded-lg [&_img]:bg-white',
                                tiles ? 'aspect-square w-full' : 'size-[80px]',
                            ]}
                        >
                            <Thumb
                                file={{ sha256: entry.picture, kind: 'photo' }}
                                size={tiles ? 640 : 320}
                            />
                        </a>
                    {:else if pictures || tiles}
                        <span
                            class={[
                                'grid shrink-0 place-items-center rounded-lg bg-muted text-muted-foreground',
                                tiles ? 'aspect-square w-full' : 'size-[80px]',
                            ]}
                            title={t.archive.noPicture}
                        >
                            <ImageOff class="size-5" />
                            <span class="sr-only">{t.archive.noPicture}</span>
                        </span>
                    {/if}
                    <div class="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-4">
                        <div class="min-w-0 flex-1 basis-24 wrap-anywhere">
                            {#if name}
                                {const long = $derived(tiles && name.length > LONG)}
                                <p
                                    class={[
                                        section === 'profile' && 'text-muted-foreground',
                                        long && !opened.includes(entry.id) && 'line-clamp-3',
                                    ]}
                                >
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
                                {#if long && !opened.includes(entry.id)}
                                    <button
                                        type="button"
                                        class="min-h-11 md:min-h-9 {LINK}"
                                        onclick={() => (opened = [...opened, entry.id])}
                                    >
                                        {t.archive.showAll}
                                    </button>
                                {/if}
                            {/if}
                            {#if entry.hidden}
                                <p class="text-muted-foreground italic">{t.archive.hidden}</p>
                            {:else if entry.text === null}
                                <p class="text-muted-foreground italic">{t.people.textLeftOut}</p>
                            {:else if entry.text}
                                <p class="whitespace-pre-line">{entry.text}</p>
                            {:else if section === 'gifts'}
                                <p class="text-muted-foreground">{t.people.giftOnly}</p>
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
                    </div>
                </li>
            {/each}
        </ul>
    {:else}
        <Empty title={t.archive.none} />
    {/if}
</ListPage>
