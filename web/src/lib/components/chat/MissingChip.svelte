<!-- An attachment without a file: what it was, and why it is not here. -->
<script lang="ts">
    import type { Component } from 'svelte';
    import { Popover } from 'bits-ui';
    import ChartBar from '@lucide/svelte/icons/chart-bar-decreasing';
    import ExternalLink from '@lucide/svelte/icons/external-link';
    import FileText from '@lucide/svelte/icons/file-text';
    import Forward from '@lucide/svelte/icons/forward';
    import Gift from '@lucide/svelte/icons/gift';
    import ImageOff from '@lucide/svelte/icons/image-off';
    import Link from '@lucide/svelte/icons/link';
    import MicOff from '@lucide/svelte/icons/mic-off';
    import Music from '@lucide/svelte/icons/music';
    import Newspaper from '@lucide/svelte/icons/newspaper';
    import Paperclip from '@lucide/svelte/icons/paperclip';
    import Phone from '@lucide/svelte/icons/phone';
    import Sticker from '@lucide/svelte/icons/sticker';
    import VideoOff from '@lucide/svelte/icons/video-off';
    import Note from '#lib/components/common/Note.svelte';
    import { t } from '#lib/i18n/index.ts';
    import type { Attachment, Category } from '#lib/types/api.ts';

    let { attachment }: { attachment: Attachment } = $props();

    const ICONS: Record<Category, Component<{ class?: string }>> = {
        photo: ImageOff,
        video: VideoOff,
        doc: FileText,
        voice: MicOff,
        audio: Music,
        sticker: Sticker,
        wall: Newspaper,
        link: Link,
        forward: Forward,
        call: Phone,
        gift: Gift,
        poll: ChartBar,
        other: Paperclip,
    };
    const Icon = $derived(ICONS[attachment.category]);
    const reason = $derived(attachment.reason ?? 'no_details');
    // The archive says how many messages were attached, and names stories and playlists.
    const label = $derived(
        ['forward', 'other'].includes(attachment.category)
            ? attachment.type
            : t.categories[attachment.category],
    );
    /** Inside of a line. `VK` at the beginning stays as it is. */
    const inLine = (text: string) => text.replace(/^\p{Lu}(?=\p{Ll})/u, (c) => c.toLowerCase());
    const onVk = $derived(/^https?:\/\/([\w-]+\.)*vk\.(com|ru)\//.test(attachment.link ?? ''));
</script>

<Popover.Root>
    <Popover.Trigger
        data-testid="missing"
        class="inline-flex min-h-8 max-w-full items-center gap-2 rounded-md border border-current/15 px-2 py-1 text-left text-[0.8125rem] opacity-85 hover:opacity-100"
    >
        <Icon class="size-3.5 shrink-0 opacity-75" />
        <span>
            {label}{reason === 'not_in_export' ? '' : `: ${inLine(t.reasons[reason])}`}
        </span>
    </Popover.Trigger>
    <Popover.Portal>
        <Popover.Content
            side="top"
            sideOffset={6}
            collisionPadding={8}
            class="z-40 w-72 rounded-lg border bg-popover p-3 text-sm text-popover-foreground shadow-lg"
        >
            <p class="font-medium">{t.reasons[reason]}</p>
            <p class="mt-1 text-muted-foreground"><Note text={t.reasonHelp[reason]} /></p>
            {#if attachment.link}
                <a
                    href={attachment.link}
                    target="_blank"
                    rel="noopener noreferrer external"
                    class="mt-2 inline-flex min-h-8 items-center gap-1.5 font-medium text-primary hover:underline"
                >
                    {onVk ? t.media.openOriginal : t.media.openExternal}
                    <ExternalLink class="size-3.5" />
                </a>
            {/if}
        </Popover.Content>
    </Popover.Portal>
</Popover.Root>
