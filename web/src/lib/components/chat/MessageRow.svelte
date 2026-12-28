<script lang="ts">
    import { isViewable, messageHref } from '#lib/api.ts';
    import Avatar from '#lib/components/common/Avatar.svelte';
    import DocumentCard from '#lib/components/media/DocumentCard.svelte';
    import VoicePlayer from '#lib/components/media/VoicePlayer.svelte';
    import { fullDate, longDate, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { Attachment, MediaFile } from '#lib/types/api.ts';
    import type { MessageRowModel } from '#lib/utils/conversation.ts';
    import Album from './Album.svelte';
    import MessageText from './MessageText.svelte';
    import MissingChip from './MissingChip.svelte';

    interface Props {
        chat: number;
        row: MessageRowModel;
        /** The message that the address points to. */
        anchored: boolean;
        onlink: (id: string, event: MouseEvent) => void;
        viewHref: (id: number) => string;
        onview: (id: number, event: MouseEvent) => void;
    }
    let { chat, row, anchored, onlink, viewHref, onview }: Props = $props();

    type Stored = Attachment & { file: MediaFile };
    const message = $derived(row.message);
    const own = $derived(message.own);
    const album = $derived(message.attachments.filter(isViewable) as Stored[]);
    const files = $derived(message.attachments.filter((a) => a.file && !isViewable(a)) as Stored[]);
    const missing = $derived(message.attachments.filter((a) => !a.file));
    const hasBody = $derived(!!message.text || files.length > 0 || missing.length > 0);
    const named = $derived(row.withAuthor && row.first);
    const author = $derived(own ? t.you : (message.sender ?? t.unknownSender));
    const when = $derived(
        message.date ? `${fullDate(message.date)}, ${message.time}` : message.time,
    );
</script>

{#if row.day}
    <div class="flex justify-center pt-5 pb-2">
        <time
            datetime={row.day}
            class="rounded-full bg-muted px-3 py-1 text-xs font-medium text-muted-foreground"
        >
            {longDate(row.day)}
        </time>
    </div>
{/if}
<article data-message={message.id} aria-label="{author}, {when}" class="group/message px-3 md:px-6">
    {#if row.notice}
        <p
            class={[
                'mx-auto mt-2 w-fit max-w-prose rounded-lg px-3 py-1 text-center text-[0.8125rem] text-muted-foreground',
                anchored && 'relative z-1 animate-anchor',
            ]}
            title={when}
        >
            {message.text}
        </p>
    {:else}
        <div
            class={[
                'mx-auto flex max-w-4xl items-end gap-2',
                row.first ? 'pt-2.5' : 'pt-1',
                own && 'flex-row-reverse',
            ]}
        >
            {#if row.withAuthor}
                <div class="w-8 shrink-0 self-start">
                    {#if row.first}
                        <Avatar
                            id={message.senderId ?? 0}
                            name={author}
                            class="size-8 text-[0.6875rem]"
                        />
                    {/if}
                </div>
            {/if}
            <div
                class={[
                    'flex max-w-[min(34rem,84%)] min-w-0 flex-col rounded-2xl',
                    own ? 'bg-own text-own-foreground' : 'bg-card ring-1 ring-border dark:ring-0',
                    !row.first && (own ? 'rounded-tr-md' : 'rounded-tl-md'),
                    !row.last && (own ? 'rounded-br-md' : 'rounded-bl-md'),
                    anchored && 'relative z-1 animate-anchor',
                ]}
            >
                {#if named}
                    <p class="px-3 pt-1.5 text-[0.8125rem] font-semibold text-muted-foreground">
                        {#if message.senderId !== null && !own}
                            <a href={link(`/people/${message.senderId}`)} class="hover:underline">
                                {author}
                            </a>
                        {:else}
                            {author}
                        {/if}
                    </p>
                {/if}
                {#if album.length}
                    <div class={['p-1', named && 'pt-1.5']}>
                        <Album items={album} date={message.date} href={viewHref} onopen={onview} />
                    </div>
                {/if}
                {#if hasBody}
                    <div
                        class={[
                            'flex flex-col items-start gap-1.5 px-3 pb-1.5',
                            !named && 'pt-1.5',
                        ]}
                    >
                        {#if message.text}<MessageText text={message.text} />{/if}
                        {#each files as { id, file } (id)}
                            {#if file.kind === 'audio'}
                                <VoicePlayer {file} />
                            {:else}
                                <DocumentCard {file} />
                            {/if}
                        {/each}
                        {#each missing as attachment (attachment.id)}
                            <MissingChip {attachment} />
                        {/each}
                    </div>
                {:else if !album.length}
                    <p class="px-3 py-1.5 text-muted-foreground italic">{t.chat.noText}</p>
                {/if}
            </div>
            <a
                href={messageHref(chat, message.id)}
                onclick={(event) => onlink(message.id, event)}
                aria-label={t.chat.messageLink(message.time)}
                title={when}
                class={[
                    'shrink-0 rounded px-0.5 pb-1 figures text-xs text-muted-foreground transition-opacity hover:text-foreground focus-visible:opacity-100',
                    !row.last && 'opacity-0 group-hover/message:opacity-100',
                ]}
            >
                {message.time}
            </a>
        </div>
    {/if}
</article>
