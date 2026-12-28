import { rmSync } from 'node:fs';
import { mkdtemp, readFile } from 'node:fs/promises';
import { availableParallelism, tmpdir } from 'node:os';
import { join } from 'node:path';
import sharp from 'sharp';
import { gpx, minutes, notes, report, sheet, zip } from './documents.ts';
import { Random } from './random.ts';
import { draw, type Moment, type Scene } from './scenes/index.ts';

// The jobs already run side by side, and no picture is drawn twice.
sharp.concurrency(1);
sharp.cache(false);

export interface File {
    data: Uint8Array;
    ext: string;
    type: string;
    /** Of pictures. */
    size?: { w: number; h: number };
}

/** Phones hold a picture upright or across, and some programs cut it square. */
const SIZES = [
    { w: 1280, h: 853 },
    { w: 1280, h: 960 },
    { w: 853, h: 1280 },
    { w: 960, h: 1280 },
    { w: 1080, h: 1080 },
    { w: 1280, h: 720 },
];
const WEIGHTS: Partial<Record<Scene, readonly number[]>> = {
    screen: [1, 0, 0, 0, 0, 3],
    cat: [3, 3, 3, 3, 2, 0],
    poster: [1, 0, 3, 3, 3, 0],
    food: [3, 3, 1, 1, 4, 0],
    plant: [0, 0, 3, 3, 1, 0],
    room: [4, 4, 1, 1, 0, 1],
};

/** Light noise, as every camera has it. One tile is enough for all pictures. */
const GRAIN = (() => {
    const [size, random] = [256, new Random('grain')];
    const data = Buffer.alloc(size * size * 4);
    for (let i = 0; i < data.length; i += 4) {
        const value = random.next();
        data.fill(value > 0.5 ? 255 : 0, i, i + 3);
        data[i + 3] = Math.round(Math.abs(value - 0.5) * 26);
    }
    return { input: data, raw: { width: size, height: size, channels: 4 as const }, tile: true };
})();

export async function photo(scene: Scene, name: string, moment: Moment): Promise<File> {
    const random = new Random(`photo ${name}`);
    const weights = WEIGHTS[scene] ?? [5, 3, 1.5, 1.5, 1.5, 1];
    const size = random.weighted(SIZES, (_, i) => weights[i]!);
    const picture = sharp(Buffer.from(draw(scene, size, random, moment)));
    if (scene !== 'screen' && scene !== 'poster') picture.composite([GRAIN]);
    const data = await picture.flatten().jpeg({ quality: 74 }).toBuffer();
    return { data: new Uint8Array(data), ext: 'jpg', type: 'image/jpeg', size };
}

export async function gift(name: string): Promise<File> {
    const size = { w: 256, h: 256 };
    const svg = draw('gift', size, new Random(`gift ${name}`), { month: 6, hour: 12 });
    const data = await sharp(Buffer.from(svg)).png({ palette: true, colours: 96 }).toBuffer();
    return { data: new Uint8Array(data), ext: 'png', type: 'image/png', size };
}

/** Without dates and names of programs, so that every build gives the same bytes. */
const PLAIN = ['-map_metadata', '-1', '-fflags', '+bitexact', '-flags:v', '+bitexact'];

/** Gets its input in parts, because all pictures of a video together need much memory. */
async function ffmpeg(
    args: string[],
    parts: number,
    input: (part: number) => Promise<Uint8Array>,
    output: string,
): Promise<Uint8Array> {
    const command = ['ffmpeg', '-v', 'error', '-y', '-threads', '1', ...args, output];
    const run = Bun.spawn(command, { stdin: 'pipe', stdout: 'ignore', stderr: 'pipe' });
    for (let i = 0; i < parts; i++) {
        run.stdin.write(await input(i));
        await run.stdin.flush();
    }
    await run.stdin.end();
    const problems = await new Response(run.stderr).text();
    if (await run.exited) throw new Error(`ffmpeg failed: ${problems.slice(0, 500)}`);
    return new Uint8Array(await readFile(output));
}

const FPS = 12;

export async function video(
    scene: Scene,
    name: string,
    moment: Moment,
    folder: string,
): Promise<File> {
    const random = new Random(`video ${name}`);
    const size = { w: 640, h: 360 };
    const frames = FPS * random.int(4, 7);
    const picture = async (i: number) => {
        // The same random numbers for every frame: only what depends on the time moves.
        const svg = draw(scene, size, new Random(`film ${name}`), moment, 0.001 + i / FPS);
        return new Uint8Array(await sharp(Buffer.from(svg)).removeAlpha().raw().toBuffer());
    };
    const from = ['-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', `${size.w}x${size.h}`];
    const codec = ['-c:v', 'libx264', '-preset', 'medium', '-crf', '27', '-maxrate', '420k'];
    const args = [...from, '-r', String(FPS), '-i', '-', ...codec, '-bufsize', '600k', '-an'];
    args.push('-pix_fmt', 'yuv420p', '-x264-params', 'threads=1', '-movflags', '+faststart');
    const data = await ffmpeg([...args, ...PLAIN], frames, picture, join(folder, `${name}.mp4`));
    return { data, ext: 'mp4', type: 'video/mp4', size };
}

const RATE = 22_050;

/** A soft hum with the rhythm of speech: phrases of syllables, with pauses for breath. */
export async function voice(name: string, deep: boolean, folder: string): Promise<File> {
    const random = new Random(`voice ${name}`);
    const seconds = Math.min(25, 3 + 5 * random.spread(0.7));
    const samples = new Int16Array(Math.round(seconds * RATE));
    const base = deep ? random.between(105, 130) : random.between(175, 215);
    let phase = 0;
    for (let at = 0.15; at < seconds - 0.4; at += random.between(0.25, 0.65)) {
        const syllables = random.int(4, 13);
        for (let i = 0; i < syllables && at < seconds - 0.25; i++) {
            const length = random.between(0.09, 0.24);
            const loud = random.between(0.35, 1) * (i ? 1 : 1.1);
            // The voice falls towards the end of a sentence.
            const tone = base * (1.18 - (i / syllables) * 0.3) * random.between(0.94, 1.08);
            const open = random.between(0.15, 0.6);
            const first = Math.floor(at * RATE);
            const count = Math.floor(length * RATE);
            for (let k = 0; k < count && first + k < samples.length; k++) {
                const envelope = Math.sin((k / count) * Math.PI) ** 0.8;
                phase += (2 * Math.PI * tone * (1 + 0.012 * Math.sin(k / 640))) / RATE;
                const wave =
                    Math.sin(phase) +
                    open * Math.sin(phase * 2) +
                    open * 0.45 * Math.sin(phase * 3) +
                    0.12 * Math.sin(phase * 5);
                samples[first + k] = wave * envelope * loud * 4200;
            }
            at += length + (random.chance(0.25) ? 0.07 : 0.015);
        }
    }
    const from = ['-f', 's16le', '-ar', String(RATE), '-ac', '1', '-i', '-'];
    const codec = ['-c:a', 'libmp3lame', '-b:a', '40k', '-flags:a', '+bitexact'];
    // Without the header of the encoder, which has its version in it.
    const args = [...from, ...codec, ...PLAIN, '-id3v2_version', '0', '-write_xing', '0'];
    const data = await ffmpeg(
        args,
        1,
        async () => new Uint8Array(samples.buffer),
        join(folder, `${name}.mp3`),
    );
    return { data, ext: 'mp3', type: 'audio/mpeg' };
}

export async function document(about: string, name: string): Promise<File> {
    const random = new Random(`document ${name}`);
    switch (about) {
        case 'gpx':
            return { data: gpx(random), ext: 'gpx', type: 'application/gpx+xml' };
        case 'text':
            return random.chance(0.5)
                ? { data: notes(random), ext: 'txt', type: 'text/plain' }
                : { data: minutes(random), ext: 'docx', type: DOCX };
        case 'sheet':
            return { data: sheet(random), ext: 'csv', type: 'text/csv' };
        case 'zip': {
            const pictures = [0, 1, 2, 3].map(async (i) => {
                const taken = await photo('mountain', `${name} ${i}`, { month: 7, hour: 13 });
                return { name: `mountains-${i + 1}.jpg`, data: taken.data };
            });
            return { data: zip(await Promise.all(pictures)), ext: 'zip', type: 'application/zip' };
        }
        default:
            return { data: report(random), ext: 'pdf', type: 'application/pdf' };
    }
}
const DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

/** Runs jobs on all processors, and gives the results in the order of the jobs. */
export async function parallel<T>(jobs: readonly (() => Promise<T>)[]): Promise<T[]> {
    const results = new Array<T>(jobs.length);
    let next = 0;
    const worker = async () => {
        while (next < jobs.length) {
            const mine = next++;
            results[mine] = await jobs[mine]!();
        }
    };
    await Promise.all(Array.from({ length: Math.min(8, availableParallelism()) }, worker));
    return results;
}

/** A folder for the files of ffmpeg, which cannot write MP4 into a pipe. */
export async function withFolder<T>(work: (folder: string) => Promise<T>): Promise<T> {
    const folder = await mkdtemp(join(tmpdir(), 'vk-demo-'));
    try {
        return await work(folder);
    } finally {
        rmSync(folder, { recursive: true, force: true });
    }
}
