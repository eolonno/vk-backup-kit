import { mediaUrl } from '#lib/api.ts';

export interface Recording {
    /** An object URL. Whoever holds the recording must revoke it. */
    url: string;
    duration: number;
    /** Loudness from 0 to 1. */
    peaks: number[];
}

export const BARS = 44;
const AT_ONCE = 3;
const waiting: (() => void)[] = [];
let running = 0;

/** Loads a voice message completely; they are small. Gives the length and a real waveform. */
export async function loadRecording(sha256: string, signal: AbortSignal): Promise<Recording> {
    if (running >= AT_ONCE) await new Promise<void>((resolve) => waiting.push(resolve));
    running++;
    try {
        signal.throwIfAborted();
        const response = await fetch(mediaUrl(sha256), { signal });
        if (!response.ok) throw new Error(response.statusText);
        const blob = await response.blob();
        const context = new OfflineAudioContext(1, 1, 8000);
        const audio = await context.decodeAudioData(await blob.arrayBuffer());
        signal.throwIfAborted();
        return {
            url: URL.createObjectURL(blob),
            duration: audio.duration,
            peaks: peaksOf(audio.getChannelData(0), BARS),
        };
    } finally {
        running--;
        waiting.shift()?.();
    }
}

export function peaksOf(samples: ArrayLike<number>, bars: number): number[] {
    const size = samples.length / bars;
    const loudness = Array.from({ length: bars }, (_, bar) => {
        const start = Math.floor(bar * size);
        const end = Math.max(start + 1, Math.floor((bar + 1) * size));
        let sum = 0;
        for (let i = start; i < end; i++) sum += (samples[i] ?? 0) ** 2;
        return Math.sqrt(sum / (end - start));
    });
    const loudest = Math.max(...loudness);
    return loudness.map((value) => (loudest ? value / loudest : 0));
}
