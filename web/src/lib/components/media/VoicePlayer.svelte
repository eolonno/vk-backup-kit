<script lang="ts">
    import Pause from '@lucide/svelte/icons/pause';
    import Play from '@lucide/svelte/icons/play';
    import { toast } from 'svelte-sonner';
    import { mediaUrl } from '#lib/api.ts';
    import { duration as length, t } from '#lib/i18n/index.ts';
    import { nowPlaying } from '#lib/state/audio.ts';
    import type { MediaFile } from '#lib/types/api.ts';
    import { BARS, loadRecording, type Recording } from '#lib/utils/waveform.ts';

    let { file }: { file: MediaFile } = $props();

    /** Larger recordings are streamed, without a waveform. */
    const SMALL = 1_500_000;
    const FLAT = new Array<number>(BARS).fill(0);

    let recording = $state.raw<Recording | null>(null);
    let failed = $state(false);
    let audio = $state<HTMLAudioElement>();
    let paused = $state(true);
    let time = $state(0);
    let streamed = $state(NaN);
    let rate = $state(1);

    const total = $derived(recording?.duration ?? (Number.isFinite(streamed) ? streamed : 0));
    const peaks = $derived(recording?.peaks ?? FLAT);
    const progress = $derived(total ? Math.min(1, time / total) : 0);

    /** Loads when the message stays in view for a moment, so that fast scrolling costs nothing. */
    function lazy(node: HTMLElement) {
        if (file.size > SMALL) return;
        const abort = new AbortController();
        let timer: ReturnType<typeof setTimeout> | undefined;
        let url: string | undefined;
        const load = async () => {
            observer.disconnect();
            try {
                const loaded = await loadRecording(mediaUrl(file.sha256), abort.signal);
                url = loaded.url;
                recording = loaded;
            } catch {
                // It can still play as a stream, or say why not.
            }
        };
        const observer = new IntersectionObserver((entries) => {
            clearTimeout(timer);
            if (entries.at(-1)!.isIntersecting) timer = setTimeout(load, 250);
        });
        observer.observe(node);
        return () => {
            clearTimeout(timer);
            observer.disconnect();
            abort.abort();
            if (url) URL.revokeObjectURL(url);
        };
    }

    function prepare(element: HTMLAudioElement) {
        if (!element.src) element.src = recording?.url ?? mediaUrl(file.sha256);
    }

    async function toggle() {
        if (!audio) return;
        if (!paused) return audio.pause();
        prepare(audio);
        nowPlaying.start(audio);
        audio.playbackRate = rate;
        try {
            await audio.play();
        } catch (error) {
            if ((error as Error).name === 'AbortError') return;
            failed = true;
            toast.error(t.media.failed);
        }
    }

    function seek(event: Event & { currentTarget: HTMLInputElement }) {
        if (!audio) return;
        prepare(audio);
        time = audio.currentTime = (Number(event.currentTarget.value) / 100) * total;
    }

    function faster() {
        rate = rate === 1 ? 1.5 : rate === 1.5 ? 2 : 1;
        if (audio) audio.playbackRate = rate;
    }
</script>

<div class="flex w-72 max-w-full items-center gap-2.5 py-0.5" data-testid="voice" {@attach lazy}>
    <audio
        bind:this={audio}
        bind:paused
        bind:currentTime={time}
        bind:duration={streamed}
        preload="none"
        onended={() => (time = 0)}
    ></audio>
    <button
        type="button"
        onclick={toggle}
        disabled={failed}
        aria-label="{paused ? t.media.play : t.media.pause}: {t.categories.voice}"
        class="grid size-11 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground hover:bg-primary/90 disabled:opacity-40"
    >
        {#if paused}
            <Play class="ml-0.5 size-4.5 fill-current" />
        {:else}
            <Pause class="size-4.5 fill-current" />
        {/if}
    </button>
    <div class="min-w-0 flex-1">
        <div
            class="relative h-7 rounded has-focus-visible:outline-2 has-focus-visible:outline-ring"
        >
            <svg
                viewBox="0 0 {BARS * 3} 28"
                preserveAspectRatio="none"
                class="absolute inset-0 size-full text-primary"
                aria-hidden="true"
            >
                {#each peaks as peak, i (i)}
                    {const height = $derived(Math.max(3, peak * 26))}
                    <rect
                        x={i * 3}
                        y={14 - height / 2}
                        width="1.8"
                        {height}
                        rx="0.9"
                        fill="currentColor"
                        opacity={(i + 0.5) / BARS <= progress ? 1 : 0.4}
                    />
                {/each}
            </svg>
            <input
                type="range"
                min="0"
                max="100"
                step="0.5"
                value={progress * 100}
                oninput={seek}
                disabled={!total}
                aria-label={t.media.seek}
                aria-valuetext="{length(time)} / {length(total)}"
                class="absolute inset-0 size-full cursor-pointer opacity-0"
            />
        </div>
        <div class="flex items-center justify-between figures text-xs opacity-80">
            <span>{failed ? t.media.failed : total ? length(time || total) : '-:--'}</span>
            <button
                type="button"
                onclick={faster}
                aria-label="{t.media.speed}: {rate}×"
                class="-my-1.5 rounded px-1.5 py-1.5 hover:bg-foreground/10"
            >
                {rate}×
            </button>
        </div>
    </div>
</div>
