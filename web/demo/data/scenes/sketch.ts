import type { Random } from '../random.ts';

export type Rgb = readonly [number, number, number];

const parse = (hex: string): Rgb => {
    const value = Number.parseInt(hex.slice(1), 16);
    return [value >> 16, (value >> 8) & 255, value & 255];
};

/** From `a` (0) to `b` (1), as `#rrggbb`. */
export function mix(a: string, b: string, share: number): string {
    const [from, to] = [parse(a), parse(b)];
    const parts = from.map((value, i) => Math.round(value + (to[i]! - value) * share));
    return `#${parts.map((value) => value.toString(16).padStart(2, '0')).join('')}`;
}

/** Short numbers keep the drawings small. */
export const n = (value: number): string => String(Math.round(value * 10) / 10);

export type Point = readonly [number, number];
export type Stop = readonly [offset: number, color: string, opacity?: number];

export type Season = 'winter' | 'spring' | 'summer' | 'autumn';
export type Light = 'dawn' | 'day' | 'grey' | 'sunset' | 'night';

/** A drawing in the making. There is no text in any of them: other machines have other fonts. */
export class Sketch {
    readonly #defs: string[] = [];
    readonly #body: string[] = [];

    constructor(
        readonly w: number,
        readonly h: number,
        readonly random: Random,
        readonly season: Season,
        readonly light: Light,
        /** Seconds since the beginning of a video, or 0. */
        readonly t = 0,
        readonly wild = false,
    ) {}

    add(...parts: string[]): void {
        this.#body.push(...parts);
    }

    #define(kind: string, attributes: string, content: string): string {
        const id = `d${this.#defs.length}`;
        this.#defs.push(`<${kind} id="${id}" ${attributes}>${content}</${kind}>`);
        return `url(#${id})`;
    }

    #stops(stops: readonly Stop[]): string {
        return stops
            .map(
                ([offset, color, opacity = 1]) =>
                    `<stop offset="${offset}" stop-color="${color}" stop-opacity="${opacity}"/>`,
            )
            .join('');
    }

    /** From top to bottom, or to the right. */
    linear(stops: readonly Stop[], right = false): string {
        const end = right ? 'x2="1" y2="0"' : 'x2="0" y2="1"';
        return this.#define('linearGradient', end, this.#stops(stops));
    }

    /** Between two heights of the whole picture. */
    between(top: number, bottom: number, stops: readonly Stop[]): string {
        const place = `gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="${n(top)}" y2="${n(bottom)}"`;
        return this.#define('linearGradient', place, this.#stops(stops));
    }

    radial(stops: readonly Stop[], at = 'cx="0.5" cy="0.5" r="0.5"'): string {
        return this.#define('radialGradient', at, this.#stops(stops));
    }

    clip(shape: string): string {
        return this.#define('clipPath', '', shape);
    }

    rect(x: number, y: number, w: number, h: number, fill: string, more = ''): void {
        this.add(
            `<rect x="${n(x)}" y="${n(y)}" width="${n(w)}" height="${n(h)}" fill="${fill}" ${more}/>`,
        );
    }

    circle(x: number, y: number, r: number, fill: string, more = ''): void {
        this.add(`<circle cx="${n(x)}" cy="${n(y)}" r="${n(r)}" fill="${fill}" ${more}/>`);
    }

    ellipse(x: number, y: number, rx: number, ry: number, fill: string, more = ''): void {
        this.add(
            `<ellipse cx="${n(x)}" cy="${n(y)}" rx="${n(rx)}" ry="${n(ry)}" fill="${fill}" ${more}/>`,
        );
    }

    path(d: string, fill: string, more = ''): void {
        this.add(`<path d="${d}" fill="${fill}" ${more}/>`);
    }

    /** A line with round ends. */
    line(d: string, color: string, width: number, more = ''): void {
        this.path(
            d,
            'none',
            `stroke="${color}" stroke-width="${n(width)}" stroke-linecap="round" stroke-linejoin="round" ${more}`,
        );
    }

    /** Soft light around a place. */
    glow(x: number, y: number, r: number, color: string, strength = 0.8): void {
        const fill = this.radial([
            [0, color, strength],
            [0.35, color, strength * 0.4],
            [1, color, 0],
        ]);
        this.circle(x, y, r, fill);
    }

    group(attributes: string, draw: () => void): void {
        this.add(`<g ${attributes}>`);
        draw();
        this.add('</g>');
    }

    toString(): string {
        const { w, h } = this;
        return (
            `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">` +
            `<defs>${this.#defs.join('')}</defs>${this.#body.join('')}</svg>`
        );
    }
}

/** Heights of hills between 0 and 1, from left to right. More `detail` makes them rougher. */
export function ridge(random: Random, points: number, detail: number): number[] {
    const waves = Array.from({ length: 6 }, (_, i) => ({
        size: detail ** i,
        speed: (1.3 + random.next()) * 1.75 ** i,
        shift: random.next() * 7,
    }));
    const values = Array.from({ length: points }, (_, i) =>
        waves.reduce((sum, { size, speed, shift }) => {
            const x = (i / points) * speed * 3 + shift;
            return sum + size * (1 - 2 * Math.abs((x % 1) - 0.5) + Math.sin(x * 2) * 0.35);
        }, 0),
    );
    const [low, high] = [Math.min(...values), Math.max(...values)];
    return values.map((value) => (value - low) / (high - low || 1));
}

/** A line of hills, closed at the bottom of the picture. */
export function hills(s: Sketch, top: number, height: number, detail: number): string {
    const values = ridge(s.random, 90, detail);
    const points = values.map(
        (value, i) => `${n((i / 89) * s.w)} ${n(top + (1 - value) * height)}`,
    );
    return `M0 ${s.h}L${points.join('L')}L${s.w} ${s.h}Z`;
}

/** A closed, soft shape through some points. */
export function blob(points: readonly Point[]): string {
    const at = (i: number) => points[(i + points.length) % points.length]!;
    const middle = (a: Point, b: Point): Point => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    const start = middle(at(-1), at(0));
    const curves = points.map((point, i) => {
        const end = middle(point, at(i + 1));
        return `Q${n(point[0])} ${n(point[1])} ${n(end[0])} ${n(end[1])}`;
    });
    return `M${n(start[0])} ${n(start[1])}${curves.join('')}Z`;
}

/** Uneven circles, for crowns of trees, clouds and food. */
export function lump(random: Random, x: number, y: number, rx: number, ry: number): string {
    const count = 9;
    return blob(
        Array.from({ length: count }, (_, i): Point => {
            const angle = (i / count) * Math.PI * 2;
            const r = random.between(0.85, 1.25);
            return [x + Math.cos(angle) * rx * r, y + Math.sin(angle) * ry * r];
        }),
    );
}

interface Sky {
    stops: Stop[];
    horizon: string;
    sun: string;
    /** Color of the things in front. */
    shade: string;
}

const SKIES: Record<Light, Sky[]> = {
    dawn: [
        sky('#7d9cc9', '#f3c9b9', '#fbe6cf', '#fff1d6', '#3a4a63'),
        sky('#8fa8d6', '#e9c4d4', '#fde3d0', '#fff3e0', '#41506e'),
    ],
    day: [
        sky('#3f86c9', '#8fc1e6', '#dcedf5', '#fffdf0', '#2c4a55'),
        sky('#4c97d3', '#a5d0ea', '#eaf4f4', '#fffef5', '#2f5148'),
        sky('#5aa0c8', '#b0d6df', '#f2f1e2', '#fffbe8', '#36504a'),
    ],
    grey: [
        sky('#8796a5', '#b4bfc8', '#dce0e1', '#f3f3ee', '#3d4a52'),
        sky('#93a0ab', '#c3c9cd', '#e6e4de', '#f6f3ea', '#454e52'),
    ],
    sunset: [
        sky('#3c4a86', '#d9738a', '#fcb56f', '#fff0c2', '#2a2440'),
        sky('#5a5a9c', '#e98d7d', '#fdd08a', '#fff4cf', '#332a45'),
        sky('#2f5a8a', '#e3a07a', '#fbd59a', '#fff2cc', '#26323f'),
    ],
    night: [
        sky('#070d24', '#152350', '#33457a', '#f5f1dc', '#050914'),
        sky('#0a1030', '#22285c', '#4a4a7f', '#f3eedd', '#070a1a'),
    ],
};

function sky(top: string, middle: string, horizon: string, sun: string, shade: string): Sky {
    return {
        stops: [
            [0, top],
            [0.55, middle],
            [1, horizon],
        ],
        horizon,
        sun,
        shade,
    };
}

/** Sky down to `horizon`, with a sun or moon, clouds or stars. */
export function drawSky(s: Sketch, horizon: number, clouds = 4): Sky & { x: number; y: number } {
    const { random, w, light } = s;
    const found = random.pick(SKIES[light]);
    s.rect(0, 0, w, s.h, found.horizon);
    s.rect(0, 0, w, horizon + 1, s.linear(found.stops));
    const x = w * random.between(0.18, 0.82);
    const y = horizon * (light === 'sunset' || light === 'dawn' ? 0.86 : random.between(0.2, 0.42));
    if (light === 'night') stars(s, horizon);
    if (light !== 'grey') {
        const r = Math.min(w, s.h) * (light === 'night' ? 0.035 : 0.045);
        s.glow(x, y, r * (light === 'sunset' ? 11 : 7), found.sun, light === 'night' ? 0.3 : 0.75);
        s.circle(x, y, r, found.sun, `opacity="${light === 'day' ? 0.9 : 1}"`);
    }
    const color = light === 'night' ? '#8b97c4' : mix('#ffffff', found.stops[1]![1], 0.25);
    const strength = light === 'night' ? 0.12 : light === 'grey' ? 0.5 : 0.42;
    for (let i = 0; i < clouds; i++) {
        const drift = s.t * w * 0.012 * (1 + i * 0.3);
        cloud(
            s,
            random.between(-0.1, 1) * w + drift,
            random.between(0.08, 0.66) * horizon,
            color,
            strength,
        );
    }
    return { ...found, x, y };
}

function cloud(s: Sketch, x: number, y: number, color: string, strength: number): void {
    const { random } = s;
    const width = s.w * random.between(0.12, 0.3);
    const height = width * random.between(0.08, 0.16);
    const fill = s.radial([
        [0, color, strength],
        [0.6, color, strength * 0.55],
        [1, color, 0],
    ]);
    for (let i = 0; i < 6; i++)
        s.ellipse(
            x + random.between(-0.5, 0.5) * width,
            y + random.between(-0.5, 0.4) * height,
            width * random.between(0.25, 0.5),
            height * random.between(0.6, 1.3),
            fill,
        );
}

export function stars(s: Sketch, down: number): void {
    const { random } = s;
    for (let i = 0; i < 190; i++) {
        const shine = 0.35 + random.next() * 0.65;
        const blink = s.t ? 0.75 + 0.25 * Math.sin(s.t * 3 + i) : 1;
        s.circle(
            random.next() * s.w,
            random.next() ** 1.3 * down,
            random.between(0.5, 1.9) * (s.w / 1000),
            random.pick(['#ffffff', '#dfe8ff', '#fff3d9']),
            `opacity="${n(shine * blink)}"`,
        );
    }
}

/** A fir tree that stands at `y`. */
export function fir(
    s: Sketch,
    x: number,
    y: number,
    size: number,
    color: string,
    snow = false,
): void {
    const steps = 5;
    // The right side goes down, and the left one up again.
    const down: string[] = [];
    const up: string[] = [];
    for (let i = 0; i < steps; i++) {
        const low = y - size + size * 0.1 + (size * 0.86 * (i + 1)) / steps;
        const wide = size * (0.085 + 0.042 * i) * s.random.between(0.85, 1.15);
        down.push(`L${n(x + wide)} ${n(low)}L${n(x + wide * 0.42)} ${n(low - size * 0.025)}`);
        up.unshift(`L${n(x - wide * 0.42)} ${n(low - size * 0.025)}L${n(x - wide)} ${n(low)}`);
    }
    s.rect(x - size * 0.02, y - size * 0.08, size * 0.04, size * 0.1, mix(color, '#2a1d14', 0.5));
    s.path(`M${n(x)} ${n(y - size)}${down.join('')}${up.join('')}Z`, color);
    if (!snow) return;
    for (let i = 0; i < steps; i++) {
        const low = y - size + size * 0.06 + (size * 0.86 * i) / steps;
        const wide = size * (0.03 + 0.03 * i);
        s.path(
            `M${n(x)} ${n(low - size * 0.06)}Q${n(x + wide)} ${n(low)} ${n(x + wide * 1.3)} ${n(low + size * 0.07)}Q${n(x)} ${n(low + size * 0.02)} ${n(x - wide * 1.3)} ${n(low + size * 0.07)}Q${n(x - wide)} ${n(low)} ${n(x)} ${n(low - size * 0.06)}Z`,
            '#f4f8fb',
            'opacity="0.88"',
        );
    }
}

export function birds(s: Sketch, count: number, color: string, down: number): void {
    const { random } = s;
    const [x, y] = [random.between(0.2, 0.7) * s.w, random.between(0.2, 0.6) * down];
    for (let i = 0; i < count; i++) {
        const size = s.w * random.between(0.006, 0.012);
        const bx = x + random.between(-0.12, 0.12) * s.w + s.t * s.w * 0.02;
        const by = y + random.between(-0.08, 0.08) * s.h;
        const flap = size * (0.6 + 0.35 * Math.sin(s.t * 9 + i));
        s.line(
            `M${n(bx - size)} ${n(by - flap)}Q${n(bx - size * 0.3)} ${n(by - flap)} ${n(bx)} ${n(by)}Q${n(bx + size * 0.3)} ${n(by - flap)} ${n(bx + size)} ${n(by - flap)}`,
            color,
            s.w * 0.0018,
        );
    }
}

/** Snow or leaves in the air, in front of everything. */
export function falling(s: Sketch, count: number, colors: readonly string[], size: number): void {
    const { random } = s;
    for (let i = 0; i < count; i++) {
        const depth = random.between(0.4, 1.4);
        const sway = Math.sin(s.t * 1.4 + i) * s.w * 0.008;
        const y = (random.next() * s.h + s.t * s.h * 0.11 * depth) % s.h;
        s.circle(
            random.next() * s.w + sway,
            y,
            size * depth * (s.w / 1000),
            random.pick(colors),
            `opacity="${n(0.45 + depth * 0.35)}"`,
        );
    }
}
