<script lang="ts">
    import Avatar from '#lib/components/common/Avatar.svelte';
    import { chatName, compact, shortDate, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { Chat } from '#lib/types/api.ts';

    interface Props {
        chat: Chat;
        active: boolean;
    }
    let { chat, active }: Props = $props();

    const author = $derived.by(() => {
        if (!chat.preview || chat.preview.notice) return null;
        return chat.preview.own ? t.you : chat.preview.sender?.split(' ')[0];
    });
    const text = $derived.by(() => {
        if (!chat.preview) return t.chats.empty;
        const { text, category } = chat.preview;
        return text || (category ? t.categories[category] : '');
    });
</script>

<a
    href={link(`/chats/${chat.id}`)}
    aria-current={active ? 'page' : undefined}
    class="mx-2 flex h-16 items-center gap-3 rounded-lg px-2 hover:bg-accent/60 focus-visible:-outline-offset-2 aria-[current=page]:bg-accent"
>
    <Avatar id={chat.id} name={chatName(chat)} />
    <span class="min-w-0 flex-1">
        <span class="flex items-baseline gap-2">
            <span class="truncate text-sm font-medium">{chatName(chat)}</span>
            {#if chat.lastDate}
                <time
                    datetime={chat.lastDate}
                    class="ml-auto shrink-0 text-xs text-muted-foreground"
                >
                    {shortDate(chat.lastDate)}
                </time>
            {/if}
        </span>
        <span class="mt-0.5 flex items-baseline gap-2 text-[0.8125rem] text-muted-foreground">
            <span class="truncate">
                {#if author}<span class="text-foreground/80">{author}:</span>{/if}
                {text}
            </span>
            {#if chat.messages}<span
                    class="ml-auto shrink-0 figures text-xs"
                    title="{t.chats.messages(chat.messages)}, {t.chats.files(chat.media)}"
                >
                    {compact(chat.messages)}
                </span>{/if}
        </span>
    </span>
</a>
