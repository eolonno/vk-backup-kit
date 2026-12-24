<!-- Full-screen photos and videos: previous and next across the whole chat, zoom, swipe. -->
<script lang="ts">
    import { Dialog } from 'bits-ui';
    import { untrack } from 'svelte';
    import ChevronLeft from '@lucide/svelte/icons/chevron-left';
    import ChevronRight from '@lucide/svelte/icons/chevron-right';
    import Download from '@lucide/svelte/icons/download';
    import MessageSquare from '@lucide/svelte/icons/message-square';
    import X from '@lucide/svelte/icons/x';
    import ZoomIn from '@lucide/svelte/icons/zoom-in';
    import ZoomOut from '@lucide/svelte/icons/zoom-out';
    import { toast } from 'svelte-sonner';
    import { api, downloadUrl, mediaUrl, messageHref, thumbUrl } from '#lib/api.ts';
    import { bytes, fullDate, t } from '#lib/i18n/index.ts';
    import type { MediaItem, MediaKind } from '#lib/types/api.ts';

    interface Props {
        chat: number;
        /** Attachment to show; 0 closes the viewer. */
        view: number;
        /** In the chat, the next picture is a later one; in the gallery, an earlier one. */
        nextIs: 'newer' | 'older';
        onmove: (id: number) => void;
        onclose: () => void;
    }
    let { chat, view, nextIs, onmove, onclose }: Props = $props();

    const KINDS: MediaKind[] = ['photo', 'video'];
    const MAX_ZOOM = 6;
    /** Load more when this many pictures are left. */
    const AHEAD = 5;

    /** Newest first. */
    let items = $state.raw<MediaItem[]>([]);
    let more = { newer: false, older: false };
    let busy = false;
    const index = $derived(items.findIndex((item) => item.id === view));
    const item = $derived(items[index]);
    const newer = $derived(items[index - 1]);
    const older = $derived(index >= 0 ? items[index + 1] : undefined);
    const previous = $derived(nextIs === 'newer' ? older : newer);
    const next = $derived(nextIs === 'newer' ? newer : older);

    /** The full picture has arrived; until then the thumbnail is shown. */
    let sharp = $state(false);
    let failed = $state(false);
    let zoom = $state(1);
    let pan = $state({ x: 0, y: 0 });
    let swipe = $state(0);
    let stage = $state<HTMLElement>();

    $effect(() => {
        const id = view;
        if (!id) return;
        untrack(() => {
            sharp = failed = false;
            reset();
            void ensure(id);
        });
    });

    /** Loads the pictures around `id`, and more of them near the ends. */
    async function ensure(id: number) {
        if (busy) return;
        busy = true;
        try {
            if (!items.some((entry) => entry.id === id)) {
                const page = await api.media(chat, KINDS, { around: id });
                items = page.items;
                more = { newer: page.newer, older: page.older };
            }
            const at = items.findIndex((entry) => entry.id === id);
            if (at < 0) throw new Error(t.errors.notFoundHint);
            const left = items.length - 1 - at;
            if (at < AHEAD && more.newer) {
                const page = await api.media(chat, KINDS, { after: items[0]!.id });
                items = [...page.items, ...items];
                more.newer = page.newer;
            }
            if (left < AHEAD && more.older) {
                const page = await api.media(chat, KINDS, { before: items.at(-1)!.id });
                items = [...items, ...page.items];
                more.older = page.older;
            }
        } catch (error) {
            toast.error(t.media.loadFailed, { description: (error as Error).message });
            if (view === id && !item) onclose();
        } finally {
            busy = false;
        }
        // Another picture may have been opened in the meantime.
        if (view && view !== id) void ensure(view);
    }

    function reset() {
        zoom = 1;
        pan = { x: 0, y: 0 };
        swipe = 0;
    }

    /** Keeps the point under the cursor in its place. */
    function zoomTo(value: number, clientX?: number, clientY?: number) {
        const target = Math.min(MAX_ZOOM, value);
        if (target <= 1.01 || !stage) return reset();
        const box = stage.getBoundingClientRect();
        const middle = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
        const x = (clientX ?? middle.x) - middle.x;
        const y = (clientY ?? middle.y) - middle.y;
        const factor = target / zoom;
        pan = { x: x - (x - pan.x) * factor, y: y - (y - pan.y) * factor };
        zoom = target;
    }

    function move(to: MediaItem | undefined) {
        if (to) onmove(to.id);
    }

    function onkeydown(event: KeyboardEvent) {
        if (event.metaKey || event.ctrlKey || event.altKey) return;
        // The arrow keys seek in a video that has the focus.
        if (event.target instanceof HTMLVideoElement && event.key.startsWith('Arrow')) return;
        if (event.key === 'ArrowRight' || event.key === 'j') move(next);
        else if (event.key === 'ArrowLeft' || event.key === 'k') move(previous);
        else if (event.key === '+' || event.key === '=') zoomTo(zoom * 1.5);
        else if (event.key === '-') zoomTo(zoom / 1.5);
        else if (event.key === '0') reset();
        else return;
        event.preventDefault();
    }

    // One finger or the mouse moves a zoomed picture or swipes to the next; two fingers zoom.
    // Not reactive: only the resulting pan, zoom and swipe are.
    // eslint-disable-next-line svelte/prefer-svelte-reactivity
    const pointers = new Map<number, { x: number; y: number }>();
    let pinch = 0;

    function twoFingers() {
        const [a, b] = [...pointers.values()];
        if (!a || !b) return null;
        return {
            distance: Math.hypot(a.x - b.x, a.y - b.y),
            x: (a.x + b.x) / 2,
            y: (a.y + b.y) / 2,
        };
    }

    function onpointerdown(event: PointerEvent) {
        if (event.button || item?.file.kind !== 'photo') return;
        (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
        pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
        pinch = twoFingers()?.distance ?? 0;
        swipe = 0;
    }

    function onpointermove(event: PointerEvent) {
        const from = pointers.get(event.pointerId);
        if (!from) return;
        const to = { x: event.clientX, y: event.clientY };
        pointers.set(event.pointerId, to);
        const fingers = twoFingers();
        if (fingers) {
            if (pinch) zoomTo((zoom * fingers.distance) / pinch, fingers.x, fingers.y);
            pinch = fingers.distance;
        } else if (zoom > 1) pan = { x: pan.x + to.x - from.x, y: pan.y + to.y - from.y };
        else swipe += to.x - from.x;
    }

    function onpointerup(event: PointerEvent) {
        if (!pointers.delete(event.pointerId)) return;
        pinch = 0;
        const moved = swipe;
        swipe = 0;
        if (event.type === 'pointerup' && zoom === 1 && Math.abs(moved) > 60)
            move(moved < 0 ? next : previous);
    }

    function wheel(node: HTMLElement) {
        const onwheel = (event: WheelEvent) => {
            if (item?.file.kind !== 'photo') return;
            event.preventDefault(); // needs a listener that is not passive
            zoomTo(zoom * Math.exp(-event.deltaY / 300), event.clientX, event.clientY);
        };
        node.addEventListener('wheel', onwheel, { passive: false });
        return () => node.removeEventListener('wheel', onwheel);
    }

    const BUTTON =
        'grid size-11 shrink-0 place-items-center rounded-lg text-white/80 hover:bg-white/12 hover:text-white disabled:pointer-events-none disabled:opacity-25';
</script>

<Dialog.Root
    open={view > 0}
    onOpenChange={(open) => {
        if (!open) onclose();
    }}
>
    <Dialog.Portal>
        <Dialog.Overlay class="fixed inset-0 z-50 bg-[oklch(0.13_0_0)]" />
        <Dialog.Content
            {onkeydown}
            data-testid="viewer"
            class="fixed inset-0 z-50 flex flex-col text-white outline-none"
        >
            <Dialog.Title class="sr-only">{t.media.viewer}</Dialog.Title>
            <div class="flex h-15 shrink-0 items-center gap-1 px-2">
                <Dialog.Description class="min-w-0 flex-1 pl-2 text-sm">
                    {#if item}
                        <span class="block truncate font-medium">
                            {item.message.own ? t.you : (item.message.sender ?? t.unknownSender)}
                        </span>
                        <span class="block truncate text-xs text-white/65">
                            {item.message.date ? `${fullDate(item.message.date)}, ` : ''}{item
                                .message.time}
                            <span class="ml-2 figures max-sm:hidden">{bytes(item.file.size)}</span>
                        </span>
                    {/if}
                </Dialog.Description>
                {#if item}
                    {#if item.file.kind === 'photo'}
                        <button
                            type="button"
                            class="{BUTTON} max-sm:hidden"
                            aria-label={t.media.zoomOut}
                            title={t.media.zoomOut}
                            disabled={zoom === 1}
                            onclick={() => zoomTo(zoom / 1.5)}
                        >
                            <ZoomOut class="size-5" />
                        </button>
                        <button
                            type="button"
                            class="{BUTTON} max-sm:hidden"
                            aria-label={t.media.zoomIn}
                            title={t.media.zoomIn}
                            disabled={zoom >= MAX_ZOOM}
                            onclick={() => zoomTo(zoom * 1.5)}
                        >
                            <ZoomIn class="size-5" />
                        </button>
                    {/if}
                    <a
                        class={BUTTON}
                        href={messageHref(chat, item.message.id)}
                        aria-label={t.media.showInChat}
                        title={t.media.showInChat}
                    >
                        <MessageSquare class="size-5" />
                    </a>
                    <a
                        class={BUTTON}
                        href={downloadUrl(item.file.sha256)}
                        download={item.file.name}
                        aria-label={t.media.download}
                        title={t.media.download}
                    >
                        <Download class="size-5" />
                    </a>
                {/if}
                <Dialog.Close class={BUTTON} aria-label={t.media.close} title={t.media.close}>
                    <X class="size-5" />
                </Dialog.Close>
            </div>
            <div class="relative mb-4 min-h-0 flex-1">
                <!-- svelte-ignore a11y_no_static_element_interactions -->
                <div
                    bind:this={stage}
                    {@attach wheel}
                    {onpointerdown}
                    {onpointermove}
                    {onpointerup}
                    onpointercancel={onpointerup}
                    ondblclick={(event) => {
                        if (item?.file.kind === 'photo')
                            zoomTo(zoom > 1 ? 1 : 2.5, event.clientX, event.clientY);
                    }}
                    class={[
                        'absolute inset-0 flex items-center justify-center overflow-hidden select-none sm:mx-16',
                        item?.file.kind === 'photo' && 'touch-none',
                        zoom > 1 && 'cursor-grab active:cursor-grabbing',
                    ]}
                >
                    {#if failed}
                        <p class="text-white/70">{t.media.failed}</p>
                    {:else if item?.file.kind === 'photo'}
                        {#key item.id}
                            <div
                                class="relative size-full"
                                style="transform: translate({pan.x +
                                    swipe}px, {pan.y}px) scale({zoom})"
                            >
                                {#if !sharp}
                                    <img
                                        src={thumbUrl(item.file.sha256, 640)}
                                        alt=""
                                        draggable="false"
                                        class="absolute inset-0 size-full object-contain"
                                    />
                                {/if}
                                <img
                                    src={mediaUrl(item.file.sha256)}
                                    alt={t.media.open(
                                        t.categories.photo,
                                        item.message.date ? fullDate(item.message.date) : '',
                                    )}
                                    draggable="false"
                                    onload={() => (sharp = true)}
                                    onerror={() => (failed = true)}
                                    class={[
                                        'absolute inset-0 size-full object-contain',
                                        !sharp && 'opacity-0',
                                    ]}
                                />
                            </div>
                        {/key}
                    {:else if item}
                        {#key item.id}
                            <!-- svelte-ignore a11y_media_has_caption, a11y_autoplay -->
                            <video
                                src={mediaUrl(item.file.sha256)}
                                controls
                                autoplay
                                playsinline
                                onerror={() => (failed = true)}
                                class="size-full"
                            ></video>
                        {/key}
                    {/if}
                </div>
                <button
                    type="button"
                    class="{BUTTON} absolute top-1/2 left-2 -translate-y-1/2 max-sm:hidden"
                    aria-label={t.media.previous}
                    title={t.media.previous}
                    disabled={!previous}
                    onclick={() => move(previous)}
                >
                    <ChevronLeft class="size-6" />
                </button>
                <button
                    type="button"
                    class="{BUTTON} absolute top-1/2 right-2 -translate-y-1/2 max-sm:hidden"
                    aria-label={t.media.next}
                    title={t.media.next}
                    disabled={!next}
                    onclick={() => move(next)}
                >
                    <ChevronRight class="size-6" />
                </button>
            </div>
        </Dialog.Content>
    </Dialog.Portal>
</Dialog.Root>
