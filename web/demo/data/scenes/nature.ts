import { birds, drawSky, falling, fir, hills, lump, mix, n, type Sketch } from './sketch.ts';

const GREENS = {
    winter: ['#8fa3ad', '#5d7480', '#33474f'],
    spring: ['#8fb873', '#5f9455', '#2f5a3c'],
    summer: ['#7faa62', '#4b8148', '#24492f'],
    autumn: ['#c99a4a', '#9a6a35', '#4a3a26'],
};

/** Hills behind each other: the farther, the more they look like the sky. */
function range(s: Sketch, top: number, bottom: number, far: string, near: string, count = 4): void {
    for (let i = 0; i < count; i++) {
        const share = i / (count - 1);
        const height = (bottom - top) * (0.55 - 0.25 * share);
        const y = top + (bottom - top) * 0.62 * share;
        s.path(hills(s, y, height, 0.62 - share * 0.18), mix(far, near, 0.18 + share * 0.72));
    }
}

function firs(s: Sketch, y: number, count: number, size: number, color: string): void {
    const snow = s.season === 'winter';
    const trees = Array.from({ length: count }, () => ({
        x: s.random.next() ** 0.9 * s.w,
        size: size * s.random.between(0.55, 1.2),
    }));
    for (const tree of trees.sort((a, b) => a.size - b.size))
        fir(s, tree.x, y + s.random.between(0, 0.03) * s.h, tree.size, color, snow);
}

function tent(s: Sketch, x: number, y: number, size: number, color: string): void {
    const d = `M${n(x - size)} ${n(y)}Q${n(x - size * 0.5)} ${n(y - size * 0.95)} ${n(x)} ${n(y - size)}Q${n(x + size * 0.55)} ${n(y - size * 0.9)} ${n(x + size)} ${n(y)}Z`;
    s.ellipse(x, y, size * 1.15, size * 0.1, '#000000', 'opacity="0.25"');
    s.path(d, color);
    s.path(
        `M${n(x)} ${n(y - size)}Q${n(x + size * 0.55)} ${n(y - size * 0.9)} ${n(x + size)} ${n(y)}L${n(x + size * 0.25)} ${n(y)}Z`,
        mix(color, '#000000', 0.22),
    );
    s.path(
        `M${n(x + size * 0.02)} ${n(y - size * 0.72)}L${n(x + size * 0.24)} ${n(y)}L${n(x - size * 0.3)} ${n(y)}Z`,
        s.light === 'night' || s.light === 'sunset' ? '#ffdf9a' : mix(color, '#000000', 0.55),
    );
}

function hiker(s: Sketch, x: number, y: number, size: number, coat: string, pack: string): void {
    const step = Math.sin(s.t * 5 + x) * size * 0.05;
    s.line(
        `M${n(x)} ${n(y - size * 0.45)}L${n(x - size * 0.09 - step)} ${n(y)}`,
        '#2b2f3a',
        size * 0.1,
    );
    s.line(
        `M${n(x)} ${n(y - size * 0.45)}L${n(x + size * 0.1 + step)} ${n(y)}`,
        '#2b2f3a',
        size * 0.1,
    );
    s.rect(
        x - size * 0.27,
        y - size * 0.85,
        size * 0.2,
        size * 0.38,
        pack,
        `rx="${n(size * 0.06)}"`,
    );
    s.rect(
        x - size * 0.12,
        y - size * 0.84,
        size * 0.25,
        size * 0.44,
        coat,
        `rx="${n(size * 0.09)}"`,
    );
    s.circle(x + size * 0.01, y - size * 0.93, size * 0.095, '#e2b594');
    s.path(
        `M${n(x - size * 0.1)} ${n(y - size * 0.93)}A${n(size * 0.11)} ${n(size * 0.12)} 0 0 1 ${n(x + size * 0.12)} ${n(y - size * 0.93)}Z`,
        pack,
    );
}

export function mountain(s: Sketch): void {
    const { random, w, h } = s;
    const horizon = h * random.between(0.5, 0.62);
    const air = drawSky(s, horizon * 1.1, 3);
    const near = mix(GREENS[s.season][2]!, air.shade, s.light === 'day' ? 0.25 : 0.7);
    const top = horizon * random.between(0.28, 0.42);
    const back = hills(s, top, Math.min(horizon * 0.62, w * 0.36), 0.62);
    s.path(back, mix(air.horizon, mix('#5f7590', air.shade, 0.3), 0.62));
    // The snow gets thinner towards the valley.
    const snow = mix('#ffffff', air.horizon, 0.2);
    s.path(
        back,
        s.between(top, top + horizon * random.between(0.3, 0.5), [
            [0, snow, 0.95],
            [0.45, snow, 0.7],
            [1, snow, 0],
        ]),
    );
    range(s, horizon * 0.72, h * 0.98, air.horizon, near, random.int(3, 5));
    firs(s, h * 0.86, random.int(6, 20), h * 0.17, mix(near, '#000000', 0.12));
    s.path(hills(s, h * 0.86, h * 0.06, 0.4), mix(near, '#000000', 0.25));
    if (random.chance(0.35))
        tent(
            s,
            w * random.between(0.25, 0.75),
            h * 0.95,
            h * 0.075,
            random.pick(['#e2763a', '#d7b23c', '#4f9db0']),
        );
    else if (random.chance(0.45)) {
        const x = w * random.between(0.2, 0.6);
        for (let i = 0; i < random.int(2, 5); i++)
            hiker(
                s,
                x + i * h * 0.075 + s.t * w * 0.01,
                h * (0.95 - i * 0.006),
                h * 0.1,
                random.pick(['#c8503f', '#3f7fb0', '#d9a63c', '#5a8f5a']),
                random.pick(['#394b63', '#7a3f35', '#46604a']),
            );
    }
    if (s.light !== 'night') birds(s, random.int(0, 5), air.shade, horizon);
}

/** Water from `y` down, with the light of the sky in it. */
function water(
    s: Sketch,
    y: number,
    top: string,
    bottom: string,
    sun: { x: number; sun: string },
): void {
    const { random, w, h } = s;
    s.rect(
        0,
        y,
        w,
        h - y,
        s.between(y, h, [
            [0, top, 0.55],
            [1, bottom, 0.88],
        ]),
    );
    for (let i = 0; i < 90; i++) {
        const depth = random.next() ** 1.6;
        const width = w * (0.02 + depth * 0.13) * random.between(0.5, 1.3);
        const wave = Math.sin(s.t * 1.8 + i) * w * 0.006;
        s.ellipse(
            random.next() * w + wave,
            y + depth * (h - y),
            width,
            h * (0.0009 + depth * 0.0026),
            '#ffffff',
            `opacity="${n(0.1 + random.next() * 0.16)}"`,
        );
    }
    for (let i = 0; i < 46; i++) {
        const depth = random.next();
        const wide = w * (0.01 + depth * 0.055);
        const shine = 0.35 + 0.3 * Math.sin(s.t * 4 + i * 1.7);
        s.ellipse(
            sun.x + random.between(-1, 1) * wide,
            y + depth * (h - y) * 0.92,
            wide * 0.55,
            h * (0.0012 + depth * 0.0026),
            sun.sun,
            `opacity="${n(s.light === 'grey' ? 0.1 : shine + 0.1)}"`,
        );
    }
}

export function lake(s: Sketch): void {
    const { random, w, h } = s;
    const shore = h * random.between(0.5, 0.6);
    const air = drawSky(s, shore, 4);
    const near = mix(GREENS[s.season][1]!, air.shade, s.light === 'day' ? 0.3 : 0.75);
    const layers = [0, 1, 2].map((i) => ({
        d: hills(s, shore * (0.55 + i * 0.16), shore * (0.34 - i * 0.07), 0.55 - i * 0.05),
        color: mix(air.horizon, near, 0.3 + i * 0.32),
    }));
    const clip = s.clip(`<rect width="${w}" height="${n(shore)}"/>`);
    const land = () => {
        for (const { d, color } of layers) s.path(d, color);
    };
    s.group(`clip-path="${clip}"`, land);
    s.group(`transform="translate(0 ${n(shore * 2)}) scale(1 -1)" opacity="0.6"`, () =>
        s.group(`clip-path="${clip}"`, land),
    );
    water(s, shore, air.horizon, mix(air.stops[0]![1], '#0f2a3a', 0.35), air);
    const kind = random.next();
    if (kind < 0.35) {
        // A jetty
        const x = w * random.between(0.35, 0.65);
        const wood = mix('#8a6a4a', air.shade, 0.35);
        s.path(
            `M${n(x - w * 0.018)} ${n(shore + h * 0.13)}L${n(x + w * 0.018)} ${n(shore + h * 0.13)}L${n(x + w * 0.1)} ${h}L${n(x - w * 0.1)} ${h}Z`,
            wood,
        );
        for (let i = 1; i < 12; i++) {
            const y = shore + h * 0.13 + (h * 0.87 - shore) * (i / 12) ** 1.6;
            const half = w * (0.018 + 0.082 * (i / 12) ** 1.6);
            s.line(
                `M${n(x - half)} ${n(y)}H${n(x + half)}`,
                mix(wood, '#000000', 0.35),
                h * 0.0028,
            );
        }
    } else if (kind < 0.65) {
        const [x, y] = [
            w * random.between(0.25, 0.75) + s.t * w * 0.008,
            h * random.between(0.68, 0.8),
        ];
        const size = w * 0.07;
        s.ellipse(x, y + size * 0.2, size * 1.1, size * 0.09, '#0b1c26', 'opacity="0.35"');
        s.path(
            `M${n(x - size)} ${n(y)}Q${n(x)} ${n(y + size * 0.12)} ${n(x + size)} ${n(y)}Q${n(x + size * 0.7)} ${n(y + size * 0.28)} ${n(x)} ${n(y + size * 0.28)}Q${n(x - size * 0.7)} ${n(y + size * 0.28)} ${n(x - size)} ${n(y)}Z`,
            random.pick(['#a4452f', '#30566b', '#7a5a3a']),
        );
    }
    const reed = mix(GREENS[s.season][2]!, '#000000', 0.3);
    const side = random.chance(0.5) ? 0 : w;
    for (let i = 0; i < 34; i++) {
        const x = Math.abs(side - random.next() ** 1.7 * w * 0.34);
        const tall = h * random.between(0.1, 0.3);
        const bend = random.between(-0.02, 0.02) * w + Math.sin(s.t * 1.5 + i) * w * 0.005;
        s.line(
            `M${n(x)} ${h}Q${n(x)} ${n(h - tall * 0.6)} ${n(x + bend)} ${n(h - tall)}`,
            reed,
            w * 0.0028,
        );
        if (i % 4 === 0) s.ellipse(x + bend, h - tall, w * 0.004, h * 0.017, '#5a3b22');
    }
}

export function sea(s: Sketch): void {
    const { random, w, h } = s;
    const horizon = h * random.between(0.4, 0.52);
    const air = drawSky(s, horizon, 5);
    const deep = s.light === 'day' ? '#13708f' : mix('#1c4a66', air.shade, 0.4);
    if (random.chance(0.6))
        s.path(
            `${hills(s, horizon * 0.86, horizon * 0.13, 0.45)}`,
            mix(air.horizon, air.shade, 0.4),
        );
    s.rect(
        0,
        horizon,
        w,
        h - horizon,
        s.between(horizon, h, [
            [0, mix(deep, air.horizon, 0.25)],
            [0.55, deep],
            [1, mix(deep, '#6fc7c4', 0.6)],
        ]),
    );
    water(s, horizon, mix(deep, air.horizon, 0.4), deep, air);
    const beach = h * random.between(0.76, 0.86);
    const curve = (y: number, shift: number) => {
        const wave = Math.sin(s.t * 1.1 + shift) * h * 0.012;
        return `M0 ${n(y + wave)}C${n(w * 0.25)} ${n(y - h * 0.05 + wave)} ${n(w * 0.45)} ${n(y + h * 0.06 + wave)} ${n(w * 0.7)} ${n(y + wave)}S${w} ${n(y - h * 0.03 + wave)} ${w} ${n(y - h * 0.03 + wave)}L${w} ${h}L0 ${h}Z`;
    };
    s.path(curve(beach - h * 0.035, 0), '#ffffff', 'opacity="0.35"');
    s.path(curve(beach - h * 0.012, 0.4), '#ffffff', 'opacity="0.8"');
    s.path(curve(beach, 0.8), mix('#c9ab7c', air.shade, s.light === 'day' ? 0.05 : 0.45));
    s.path(curve(beach + h * 0.03, 0.8), mix('#ead2a4', air.shade, s.light === 'day' ? 0.02 : 0.4));
    if (random.chance(0.55)) {
        const [x, y, size] = [
            w * random.between(0.15, 0.85) + s.t * w * 0.01,
            horizon + h * 0.05,
            h * 0.1,
        ];
        s.path(
            `M${n(x)} ${n(y - size)}L${n(x + size * 0.5)} ${n(y - size * 0.1)}L${n(x)} ${n(y - size * 0.1)}Z`,
            '#fbf7ec',
        );
        s.path(
            `M${n(x - size * 0.05)} ${n(y - size * 0.85)}L${n(x - size * 0.4)} ${n(y - size * 0.1)}L${n(x - size * 0.05)} ${n(y - size * 0.1)}Z`,
            '#f0d9c0',
        );
        s.path(
            `M${n(x - size * 0.5)} ${n(y - size * 0.04)}H${n(x + size * 0.55)}L${n(x + size * 0.35)} ${n(y + size * 0.12)}H${n(x - size * 0.3)}Z`,
            '#8a3f33',
        );
    }
    if (random.chance(0.6) && s.light !== 'night') {
        const [x, y, size] = [w * random.between(0.15, 0.85), h * 0.95, h * 0.15];
        const [a, b] = random.pick([
            ['#e2574c', '#fff4e3'],
            ['#2f8f9d', '#fdf3dc'],
            ['#f0b13d', '#ffffff'],
        ] as const);
        s.ellipse(x + size * 0.3, y, size * 0.9, size * 0.09, '#6b4f2f', 'opacity="0.35"');
        s.line(
            `M${n(x)} ${n(y)}L${n(x + size * 0.12)} ${n(y - size * 1.2)}`,
            '#f7f2e6',
            size * 0.035,
        );
        for (let i = 0; i < 6; i++) {
            const from = -1 + i / 3;
            const x1 = x + size * 0.12 + from * size;
            s.path(
                `M${n(x + size * 0.12)} ${n(y - size * 1.35)}Q${n(x1 + size * 0.02)} ${n(y - size * 1.3)} ${n(x1)} ${n(y - size * 0.7)}H${n(x1 + size / 3)}Q${n(x1 + size * 0.3)} ${n(y - size * 1.3)} ${n(x + size * 0.12)} ${n(y - size * 1.35)}Z`,
                i % 2 ? a : b,
            );
        }
    }
    birds(s, random.int(0, 6), mix(air.shade, '#ffffff', 0.2), horizon);
}

export function forest(s: Sketch): void {
    const { random, w, h } = s;
    const [soft, , dark] = GREENS[s.season] as [string, string, string];
    const glow = {
        dawn: '#f7e3c0',
        day: '#eef3cf',
        grey: '#dfe6e3',
        sunset: '#ffcf8f',
        night: '#4a5f86',
    }[s.light];
    const deep = s.light === 'night' ? '#0a1420' : mix(dark, '#0c1a16', 0.35);
    s.rect(
        0,
        0,
        w,
        h,
        s.linear([
            [0, mix(glow, soft, 0.25)],
            [0.6, glow],
            [1, mix(soft, dark, 0.4)],
        ]),
    );
    const light = w * random.between(0.3, 0.7);
    s.glow(light, h * 0.4, h * 0.75, glow, 0.9);
    for (let layer = 0; layer < 5; layer++) {
        const share = layer / 4;
        const color = mix(mix(glow, soft, 0.55), deep, share ** 0.8);
        const ground = h * (0.6 + share * 0.22);
        for (let i = 0; i < 16 - layer * 2; i++) {
            const x = random.next() * w;
            // Leaves a way through the middle.
            if (layer > 1 && Math.abs(x - light) < w * 0.05 * layer) continue;
            const wide = w * (0.004 + share * 0.022) * random.between(0.7, 1.3);
            if (random.chance(0.45))
                fir(
                    s,
                    x,
                    ground,
                    h * (0.34 + share * 0.42),
                    color,
                    s.season === 'winter' && layer > 1,
                );
            else {
                s.path(
                    `M${n(x - wide * 0.7)} 0L${n(x + wide * 0.6)} 0L${n(x + wide)} ${n(ground)}L${n(x - wide)} ${n(ground)}Z`,
                    color,
                );
                if (layer > 2)
                    for (let k = 0; k < 3; k++) {
                        const y = h * random.between(0.05, 0.45);
                        s.line(
                            `M${n(x)} ${n(y)}l${n(random.pick([-1, 1]) * w * 0.06)} ${n(-h * 0.05)}`,
                            color,
                            wide * 0.4,
                        );
                    }
            }
        }
        s.path(
            hills(s, ground - h * 0.02, h * 0.05, 0.5),
            mix(
                color,
                s.season === 'winter' ? '#eef4f7' : soft,
                s.season === 'winter' ? 0.75 : 0.18,
            ),
        );
        if (layer < 3)
            s.rect(
                0,
                h * 0.35,
                w,
                h * 0.4,
                s.linear([
                    [0, glow, 0],
                    [0.6, glow, 0.32],
                    [1, glow, 0],
                ]),
            );
    }
    const path = mix('#b99b6b', deep, s.light === 'night' ? 0.7 : 0.25);
    s.path(
        `M${n(light - w * 0.012)} ${n(h * 0.72)}Q${n(light + w * 0.05)} ${n(h * 0.82)} ${n(light - w * 0.17)} ${h}H${n(light + w * 0.15)}Q${n(light + w * 0.1)} ${n(h * 0.82)} ${n(light + w * 0.012)} ${n(h * 0.72)}Z`,
        s.season === 'winter' ? '#dfe8ee' : path,
    );
    if (s.light !== 'night' && s.light !== 'grey')
        for (let i = 0; i < 5; i++) {
            const x = light + (i - 2) * w * 0.09;
            s.path(
                `M${n(light)} ${n(-h * 0.1)}L${n(x + w * 0.05)} ${n(h * 0.9)}L${n(x - w * 0.02)} ${n(h * 0.9)}Z`,
                s.linear([
                    [0, '#ffffff', 0.3],
                    [1, '#ffffff', 0],
                ]),
            );
        }
    if (random.chance(0.4))
        for (let i = 0; i < random.int(3, 7); i++) {
            const [x, y, size] = [
                random.next() * w,
                h * random.between(0.88, 0.97),
                h * random.between(0.02, 0.04),
            ];
            s.rect(
                x - size * 0.2,
                y - size * 0.7,
                size * 0.4,
                size * 0.9,
                '#efe3cb',
                `rx="${n(size * 0.15)}"`,
            );
            s.path(
                `M${n(x - size * 0.8)} ${n(y - size * 0.6)}A${n(size * 0.8)} ${n(size * 0.75)} 0 0 1 ${n(x + size * 0.8)} ${n(y - size * 0.6)}Z`,
                random.pick(['#9a5a34', '#b5522f', '#7d4a2c']),
            );
        }
}

export function autumn(s: Sketch): void {
    const { random, w, h } = s;
    const ground = h * random.between(0.6, 0.68);
    const air = drawSky(s, ground, 3);
    const dim = s.light === 'day' || s.light === 'dawn' ? 0.05 : s.light === 'grey' ? 0.15 : 0.5;
    const leaves = ['#e2a22f', '#d9772b', '#c4502a', '#e8bf4c', '#a8812f', '#b3392a'].map((c) =>
        mix(c, air.shade, dim),
    );
    s.path(hills(s, ground - h * 0.16, h * 0.13, 0.5), mix(air.horizon, leaves[4]!, 0.45));
    s.rect(
        0,
        ground - h * 0.02,
        w,
        h,
        s.between(ground, h, [
            [0, mix('#c79a45', air.shade, dim)],
            [1, mix('#8a5a2a', air.shade, dim + 0.1)],
        ]),
    );
    const way = w * random.between(0.35, 0.65);
    s.path(
        `M${n(way - w * 0.015)} ${n(ground)}Q${n(way + w * 0.06)} ${n(h * 0.8)} ${n(way - w * 0.22)} ${h}H${n(way + w * 0.24)}Q${n(way + w * 0.13)} ${n(h * 0.8)} ${n(way + w * 0.015)} ${n(ground)}Z`,
        mix('#d8c4a4', air.shade, dim),
    );
    for (let i = 0; i < 9; i++) {
        const share = i / 8;
        const side = i % 2 ? 1 : -1;
        const x = way + side * w * (0.05 + share * 0.42) * random.between(0.85, 1.15);
        const base = ground + (h * 0.94 - ground) * share ** 1.5;
        const size = h * (0.18 + share * 0.42);
        const color = random.pick(leaves);
        s.ellipse(x, base, size * 0.35, size * 0.03, '#3a2413', 'opacity="0.25"');
        s.path(
            `M${n(x - size * 0.025)} ${n(base)}L${n(x - size * 0.014)} ${n(base - size * 0.7)}H${n(x + size * 0.014)}L${n(x + size * 0.03)} ${n(base)}Z`,
            mix('#4a3423', air.shade, 0.3),
        );
        for (let k = 0; k < 7; k++)
            s.path(
                lump(
                    random,
                    x + random.between(-0.24, 0.24) * size,
                    base - size * random.between(0.5, 1),
                    size * 0.17,
                    size * 0.14,
                ),
                mix(color, k < 3 ? '#4a2a14' : '#ffe9a8', k < 3 ? 0.22 : 0.14),
                'opacity="0.94"',
            );
    }
    for (let i = 0; i < 150; i++) {
        const depth = random.next();
        s.ellipse(
            random.next() * w,
            ground + (h - ground) * depth,
            w * (0.002 + depth * 0.006),
            w * (0.001 + depth * 0.003),
            random.pick(leaves),
            'opacity="0.85"',
        );
    }
    if (random.chance(0.45)) {
        const [x, y, size] = [way + w * random.pick([-0.27, 0.24]), h * 0.87, w * 0.11];
        const wood = mix('#6e4a2f', air.shade, 0.2);
        for (const dy of [0, 0.13, 0.36])
            s.rect(x - size / 2, y - size * 0.45 + dy * size, size, size * 0.08, wood, 'rx="3"');
        for (const dx of [-0.4, 0.36])
            s.rect(x + dx * size, y - size * 0.45, size * 0.05, size * 0.62, '#2d2a2c');
    }
    falling(s, 26, leaves, 5);
}

export function snow(s: Sketch): void {
    const { random, w, h } = s;
    const ground = h * random.between(0.55, 0.66);
    const air = drawSky(s, ground, 3);
    const white = s.light === 'night' ? '#8fa3cc' : mix('#f7fafc', air.horizon, 0.3);
    s.path(hills(s, ground - h * 0.15, h * 0.15, 0.5), mix(white, air.stops[1]![1], 0.35));
    const tree = mix('#2f4f4b', air.shade, s.light === 'night' ? 0.6 : 0.25);
    for (let i = 0; i < 22; i++)
        fir(
            s,
            random.next() * w,
            ground + h * 0.02,
            h * random.between(0.08, 0.17),
            mix(tree, white, 0.35),
            true,
        );
    s.path(hills(s, ground, h * 0.07, 0.4), white);
    const cabins = random.chance(0.6) ? random.int(1, 2) : 0;
    for (let i = 0; i < cabins; i++) {
        // A house with light in the windows
        const [x, y, size] = [
            w * (0.32 + i * 0.25),
            h * random.between(0.7, 0.76),
            Math.min(w * 0.17, h * random.between(0.13, 0.2)),
        ];
        const wall = mix(random.pick(['#9a5a3e', '#6b7f8f', '#b08a5a']), air.shade, 0.25);
        s.rect(x, y - size * 0.55, size * 1.1, size * 0.55, wall);
        s.path(
            `M${n(x - size * 0.12)} ${n(y - size * 0.5)}L${n(x + size * 0.55)} ${n(y - size * 1.05)}L${n(x + size * 1.22)} ${n(y - size * 0.5)}Z`,
            '#ffffff',
            `stroke="#a9bccb" stroke-width="${n(size * 0.025)}"`,
        );
        s.glow(x + size * 0.55, y - size * 0.25, size, '#ffd98a', 0.35);
        for (const dx of [0.18, 0.66])
            s.rect(x + dx * size, y - size * 0.4, size * 0.24, size * 0.24, '#ffd98a');
    }
    s.path(hills(s, h * 0.74, h * 0.09, 0.35), mix(white, '#ffffff', 0.35));
    for (let i = 0; i < random.int(2, 6); i++)
        fir(
            s,
            random.pick([random.between(0, 0.2), random.between(0.82, 1)]) * w,
            h * random.between(0.88, 1),
            h * random.between(0.3, 0.55),
            tree,
            true,
        );
    if (random.chance(0.3)) {
        const [x, y, r] = [w * random.between(0.35, 0.65), h * 0.93, h * 0.06];
        for (const [dy, size] of [
            [0, 1],
            [1.45, 0.74],
            [2.5, 0.52],
        ] as const)
            s.circle(x, y - dy * r, r * size, '#ffffff', 'stroke="#c4d3df" stroke-width="2"');
        s.path(
            `M${n(x)} ${n(y - r * 2.5)}l${n(r * 0.6)} ${n(r * 0.12)}l${n(-r * 0.6)} ${n(r * 0.08)}Z`,
            '#e8842c',
        );
        for (const dx of [-0.18, 0.18]) s.circle(x + dx * r, y - r * 2.66, r * 0.06, '#22303c');
        s.line(
            `M${n(x - r * 0.5)} ${n(y - r * 2)}Q${n(x)} ${n(y - r * 1.75)} ${n(x + r * 0.5)} ${n(y - r * 2)}`,
            '#c8483c',
            r * 0.22,
        );
    }
    falling(s, 130, ['#ffffff'], 2.6);
}

/** Tents between the trees, with a fire in front. */
export function camp(s: Sketch): void {
    const { random, w, h } = s;
    const ground = h * random.between(0.6, 0.7);
    const air = drawSky(s, ground, 3);
    const dim = { dawn: 0.2, day: 0.2, grey: 0.35, sunset: 0.72, night: 0.72 }[s.light];
    const near = mix(GREENS[s.season][2]!, air.shade, dim);
    s.path(hills(s, ground * 0.62, h * 0.2, 0.5), mix(air.horizon, near, 0.4));
    firs(s, ground + h * 0.02, 16, h * 0.24, mix(near, air.horizon, 0.3));
    const grass = s.season === 'winter' ? '#eef4f8' : GREENS[s.season][1]!;
    s.path(hills(s, ground, h * 0.04, 0.4), mix(grass, air.shade, dim * 0.8));
    for (const x of [random.between(0, 0.14), random.between(0.86, 1)])
        fir(s, x * w, h * 0.92, h * random.between(0.55, 0.8), near, s.season === 'winter');
    const colors = random.shuffle(['#e2763a', '#d7b23c', '#4f9db0', '#8a5a7a']);
    const size = Math.min(w, h) * 0.15;
    const count = random.int(1, 3);
    for (let i = 0; i < count; i++)
        tent(s, w * (0.2 + i * 0.2), h * (0.79 + (i % 2) * 0.03), size, colors[i]!);
    const [x, y, fire] = [w * random.between(0.74, 0.82), h * 0.9, size * 0.5];
    s.glow(x, y - fire * 0.4, fire * 6, '#ffb45a', 0.55);
    for (const side of [-1, 1]) {
        const log = `M${n(x - side * fire * 0.7)} ${n(y)}L${n(x + side * fire * 0.6)} ${n(y - fire * 0.18)}`;
        s.line(log, '#4a3020', fire * 0.17);
    }
    const flames = [
        [0.42, 1.5, '#e8642c'],
        [0.28, 1.05, '#f7a83a'],
        [0.14, 0.6, '#fff0b0'],
    ] as const;
    for (const [wide, tall, color] of flames) {
        const [low, top] = [n(y - fire * 0.1), n(y - fire * tall)];
        const [side, middle] = [fire * wide, n(y - fire * tall * 0.5)];
        const tip = n(x + Math.sin(s.t * 9 + wide * 9) * fire * 0.12);
        s.path(
            `M${n(x - side)} ${low}Q${n(x - side * 1.1)} ${middle} ${tip} ${top}Q${n(x + side * 1.2)} ${middle} ${n(x + side)} ${low}Z`,
            color,
        );
    }
}
