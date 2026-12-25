<!-- A photo, or the first frame of a video, that fills its box. -->
<script lang="ts">
    import ImageOff from '@lucide/svelte/icons/image-off';
    import Play from '@lucide/svelte/icons/play';
    import { mediaUrl, thumbUrl } from '#lib/api.ts';
    import { t } from '#lib/i18n/index.ts';
    import type { MediaFile } from '#lib/types/api.ts';

    interface Props {
        file: Pick<MediaFile, 'sha256' | 'kind'>;
        size?: 320 | 640;
        /** Videos tell their proportions when they load. */
        onratio?: (ratio: number) => void;
    }
    let { file, size = 320, onratio }: Props = $props();

    let phase = $state<'loading' | 'ready' | 'failed'>('loading');
    let near = $state(false);

    /**
     * Listens here instead of with `onload`, for which Svelte would put inline handlers into the
     * page that the content security policy blocks.
     */
    function picture(node: HTMLImageElement) {
        const settle = () => (phase = node.naturalWidth ? 'ready' : 'failed');
        if (node.complete) settle(); // loaded before the page became interactive
        node.addEventListener('load', settle);
        node.addEventListener('error', settle);
    }

    function watch(node: HTMLElement) {
        let timer: ReturnType<typeof setTimeout> | undefined;
        const observer = new IntersectionObserver((entries) => {
            clearTimeout(timer);
            if (entries.at(-1)!.isIntersecting) timer = setTimeout(() => (near = true), 200);
        });
        observer.observe(node);
        return () => {
            clearTimeout(timer);
            observer.disconnect();
        };
    }
</script>

<span
    class={['absolute inset-0 bg-foreground/8', phase === 'loading' && 'animate-pulse']}
    aria-hidden="true"
></span>
{#if phase === 'failed'}
    <span class="absolute inset-0 grid place-items-center text-muted-foreground">
        <ImageOff class="size-5" />
        <span class="sr-only">{t.media.failed}</span>
    </span>
{:else if file.kind === 'photo'}
    <img
        src={thumbUrl(file.sha256, size)}
        alt=""
        loading="lazy"
        decoding="async"
        draggable="false"
        {@attach picture}
        class={[
            'absolute inset-0 size-full object-cover transition-opacity duration-200',
            phase === 'loading' && 'opacity-0',
        ]}
    />
{:else}
    <span class="absolute inset-0" {@attach watch}>
        {#if near}
            <video
                src="{mediaUrl(file.sha256)}#t=0.1"
                preload="metadata"
                muted
                playsinline
                tabindex="-1"
                class="size-full object-cover"
                onloadedmetadata={(event) => {
                    const { videoWidth, videoHeight } = event.currentTarget;
                    if (videoWidth && videoHeight) onratio?.(videoWidth / videoHeight);
                }}
                onloadeddata={() => (phase = 'ready')}
                onerror={() => (phase = 'failed')}
            ></video>
        {/if}
    </span>
    <span class="pointer-events-none absolute inset-0 grid place-items-center">
        <span class="grid size-11 place-items-center rounded-full bg-black/60 text-white">
            <Play class="ml-0.5 size-5 fill-current" />
        </span>
    </span>
{/if}
