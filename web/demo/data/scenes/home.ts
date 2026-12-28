import { blob, lump, mix, n, type Sketch } from './sketch.ts';

const FUR = '#7d858e';
const DARK = '#4d555f';
const PALE = '#c9ced2';
const WALLS = [
    '#e6dccb',
    '#cfdcd8',
    '#d9cfe0',
    '#e9cdbb',
    '#c8d3de',
    '#dfe0c4',
    '#5f7a6b',
    '#3f5868',
];
const CLOTH = ['#c96f4a', '#3f7f86', '#d9a441', '#8a5a7a', '#5f7f55', '#b04a4a', '#4a6a96'];

/** A window with the weather of the day behind it. */
function pane(s: Sketch, x: number, y: number, w: number, h: number): void {
    const outside = {
        dawn: ['#9fb4dc', '#fbdcc6'],
        day: ['#7ab6df', '#e6f2f2'],
        grey: ['#a3afb8', '#dfe3e3'],
        sunset: ['#7a6aa8', '#fdc07a'],
        night: ['#0c1536', '#2f3f72'],
    }[s.light] as [string, string];
    const wood = '#f8f5ee';
    s.rect(x - w * 0.04, y - w * 0.04, w * 1.08, h + w * 0.08, wood);
    s.rect(
        x,
        y,
        w,
        h,
        s.linear([
            [0, outside[0]],
            [1, outside[1]],
        ]),
    );
    for (let i = 0; i < 6; i++) {
        const wide = w * s.random.between(0.14, 0.26);
        const tall = h * s.random.between(0.16, 0.44);
        const left = x + (i / 6) * w;
        const house = mix(outside[1], s.light === 'night' ? '#0a1024' : '#7a8a96', 0.6);
        s.rect(left, y + h - tall, Math.min(wide, x + w - left), tall, house);
        if (s.light === 'night' || s.light === 'sunset')
            s.rect(left + w * 0.03, y + h - tall * 0.7, w * 0.03, w * 0.04, '#ffd98a');
    }
    if (s.season === 'winter')
        for (let i = 0; i < 40; i++)
            s.circle(
                x + s.random.next() * w,
                y + ((s.random.next() + s.t * 0.12) % 1) * h,
                w * 0.006,
                '#ffffff',
                'opacity="0.85"',
            );
    s.rect(x + w / 2 - w * 0.02, y, w * 0.04, h, wood);
    s.rect(x, y + h * 0.36, w, w * 0.03, wood);
}

/** Leaves in a pot. `x` and `y` are where it stands. */
function pot(s: Sketch, x: number, y: number, size: number): void {
    const { random } = s;
    const green = random.pick(['#4f8a4f', '#3f7a5a', '#6a9a4a']);
    const kind = random.int(0, 2);
    const count = kind === 1 ? 13 : 9;
    for (let i = 0; i < count; i++) {
        const lean = (i / (count - 1) - 0.5) * 2;
        const tall = size * random.between(0.9, 1.4) * (1 - Math.abs(lean) * 0.35);
        const [tx, ty] = [x + lean * size * 0.8, y - size * 0.7 - tall * 0.8];
        const color = mix(green, random.pick(['#1f3f2a', '#cfe09a']), 0.22);
        s.line(
            `M${n(x)} ${n(y - size * 0.6)}Q${n(x + lean * size * 0.2)} ${n(y - size * 1.1)} ${n(tx)} ${n(ty)}`,
            color,
            size * (kind === 1 ? 0.09 : 0.035),
        );
        if (kind !== 1)
            s.ellipse(
                tx,
                ty,
                size * (kind ? 0.13 : 0.22),
                size * (kind ? 0.28 : 0.3),
                color,
                `transform="rotate(${n(lean * 65)} ${n(tx)} ${n(ty)})"`,
            );
    }
    const clay = random.pick(['#c0744f', '#e8e0d2', '#4f6f7f', '#d9a441']);
    s.path(
        `M${n(x - size * 0.42)} ${n(y - size * 0.7)}H${n(x + size * 0.42)}L${n(x + size * 0.3)} ${n(y)}H${n(x - size * 0.3)}Z`,
        s.linear(
            [
                [0, mix(clay, '#ffffff', 0.12)],
                [1, mix(clay, '#000000', 0.18)],
            ],
            true,
        ),
    );
    s.rect(
        x - size * 0.46,
        y - size * 0.76,
        size * 0.92,
        size * 0.15,
        mix(clay, '#ffffff', 0.18),
        'rx="4"',
    );
}

/** Гречка from the front: grey, with yellow eyes. `x` is her middle and `y` the floor. */
function sitting(s: Sketch, x: number, y: number, z: number, tail = true): void {
    const swing = Math.sin(s.t * 2.2) * z * 0.12;
    s.ellipse(x, y, z * 0.62, z * 0.07, '#000000', 'opacity="0.22"');
    if (tail)
        s.line(
            `M${n(x + z * 0.35)} ${n(y - z * 0.1)}Q${n(x + z * 0.85)} ${n(y - z * 0.05)} ${n(x + z * 0.72 + swing)} ${n(y - z * 0.55)}`,
            DARK,
            z * 0.13,
        );
    s.path(
        blob([
            [x - z * 0.3, y - z * 0.95],
            [x + z * 0.3, y - z * 0.95],
            [x + z * 0.52, y - z * 0.25],
            [x + z * 0.42, y + z * 0.04],
            [x - z * 0.42, y + z * 0.04],
            [x - z * 0.52, y - z * 0.25],
        ]),
        s.linear([
            [0, FUR],
            [1, mix(FUR, DARK, 0.5)],
        ]),
    );
    s.ellipse(x, y - z * 0.52, z * 0.17, z * 0.3, PALE, 'opacity="0.75"');
    for (const side of [-1, 1])
        s.ellipse(x + side * z * 0.16, y - z * 0.03, z * 0.13, z * 0.075, PALE);
    face(s, x, y - z * 1.12, z * 0.42, false);
}

function face(s: Sketch, x: number, y: number, r: number, asleep: boolean): void {
    for (const side of [-1, 1]) {
        s.path(
            `M${n(x + side * r * 0.92)} ${n(y - r * 0.2)}L${n(x + side * r * 0.86)} ${n(y - r * 1.3)}L${n(x + side * r * 0.18)} ${n(y - r * 0.8)}Z`,
            FUR,
            `stroke="${FUR}" stroke-width="${n(r * 0.1)}" stroke-linejoin="round"`,
        );
        s.path(
            `M${n(x + side * r * 0.76)} ${n(y - r * 0.5)}L${n(x + side * r * 0.76)} ${n(y - r * 1.05)}L${n(x + side * r * 0.36)} ${n(y - r * 0.75)}Z`,
            '#d9a3a0',
        );
    }
    s.ellipse(x, y, r * 1.06, r * 0.9, FUR);
    for (const dx of [-0.22, 0, 0.22])
        s.line(
            `M${n(x + dx * r)} ${n(y - r * 0.82)}l${n(dx * r * 0.2)} ${n(r * 0.28)}`,
            DARK,
            r * 0.09,
        );
    s.ellipse(x, y + r * 0.4, r * 0.5, r * 0.36, PALE);
    const blink = s.t % 3 > 2.8;
    for (const side of [-1, 1]) {
        const ex = x + side * r * 0.43;
        if (asleep || blink)
            s.line(
                `M${n(ex - r * 0.2)} ${n(y)}q${n(r * 0.2)} ${n(r * 0.16)} ${n(r * 0.4)} 0`,
                '#2b3036',
                r * 0.07,
            );
        else {
            s.ellipse(ex, y - r * 0.02, r * 0.24, r * 0.25, '#2b3036');
            s.ellipse(ex, y - r * 0.02, r * 0.21, r * 0.22, '#f2c53d');
            s.ellipse(
                ex,
                y - r * 0.02,
                r * (s.light === 'night' ? 0.13 : 0.07),
                r * 0.18,
                '#17191c',
            );
            s.circle(ex + r * 0.06, y - r * 0.1, r * 0.045, '#ffffff');
        }
        for (const lean of [-0.12, 0.04, 0.2])
            s.line(
                `M${n(x + side * r * 0.35)} ${n(y + r * 0.38)}L${n(x + side * r * 1.35)} ${n(y + r * (0.3 + lean))}`,
                '#f4f5f5',
                r * 0.02,
                'opacity="0.8"',
            );
    }
    s.path(
        `M${n(x - r * 0.1)} ${n(y + r * 0.22)}h${n(r * 0.2)}l${n(-r * 0.1)} ${n(r * 0.12)}Z`,
        '#d98a88',
        `stroke="#d98a88" stroke-width="${n(r * 0.04)}" stroke-linejoin="round"`,
    );
    s.line(
        `M${n(x)} ${n(y + r * 0.34)}v${n(r * 0.08)}q${n(-r * 0.1)} ${n(r * 0.12)} ${n(-r * 0.2)} ${n(r * 0.03)}M${n(x)} ${n(y + r * 0.42)}q${n(r * 0.1)} ${n(r * 0.12)} ${n(r * 0.2)} ${n(r * 0.03)}`,
        '#4a4044',
        r * 0.04,
    );
}

/** Rolled up, with the nose at the tail. */
function curled(s: Sketch, x: number, y: number, z: number): void {
    const breath = 1 + Math.sin(s.t * 1.6) * 0.015;
    s.ellipse(x, y, z * 1.05, z * 0.1, '#000000', 'opacity="0.22"');
    s.ellipse(
        x,
        y - z * 0.4 * breath,
        z * 0.95,
        z * 0.45 * breath,
        s.radial(
            [
                [0, mix(FUR, '#ffffff', 0.12)],
                [1, mix(FUR, DARK, 0.45)],
            ],
            'cx="0.45" cy="0.3" r="0.8"',
        ),
    );
    for (let i = 0; i < 5; i++)
        s.line(
            `M${n(x + z * (0.05 + i * 0.15))} ${n(y - z * (0.82 - i * 0.045))}q${n(z * 0.09)} ${n(z * 0.12)} ${n(z * 0.05)} ${n(z * 0.24)}`,
            DARK,
            z * 0.035,
            'opacity="0.7"',
        );
    s.line(
        `M${n(x + z * 0.86)} ${n(y - z * 0.3)}Q${n(x + z * 0.5)} ${n(y + z * 0.04)} ${n(x - z * 0.25)} ${n(y - z * 0.05)}`,
        DARK,
        z * 0.15,
    );
    face(s, x - z * 0.52, y - z * 0.36, z * 0.33, true);
}

/** On her belly, seen from the side of the head. */
function loaf(s: Sketch, x: number, y: number, z: number): void {
    s.ellipse(x, y, z * 1.1, z * 0.09, '#000000', 'opacity="0.22"');
    s.path(
        blob([
            [x - z * 0.8, y - z * 0.72],
            [x + z * 0.5, y - z * 0.82],
            [x + z * 1.08, y - z * 0.4],
            [x + z * 0.95, y + z * 0.04],
            [x - z * 0.9, y + z * 0.04],
        ]),
        s.linear([
            [0, mix(FUR, '#ffffff', 0.08)],
            [1, mix(FUR, DARK, 0.5)],
        ]),
    );
    const swing = Math.sin(s.t * 2.4) * z * 0.1;
    s.line(
        `M${n(x + z * 0.92)} ${n(y - z * 0.12)}Q${n(x + z * 1.4)} ${n(y - z * 0.02)} ${n(x + z * 1.45)} ${n(y - z * 0.35 + swing)}`,
        DARK,
        z * 0.12,
    );
    for (const dx of [-0.68, -0.32]) s.ellipse(x + dx * z, y - z * 0.02, z * 0.17, z * 0.075, PALE);
    face(s, x - z * 0.5, y - z * 0.62, z * 0.4, false);
}

export function cat(s: Sketch): void {
    const { random, w, h } = s;
    const wall = random.pick(WALLS.slice(0, 3));
    const small = Math.min(w, h);
    // One home has only so many sofas and curtains.
    const cloth = random.pick(CLOTH.slice(0, 2));
    const place = random.pick(['sill', 'sofa', 'box', 'close', 'rug', 'sill', 'sofa'] as const);
    s.rect(
        0,
        0,
        w,
        h,
        s.linear([
            [0, mix(wall, '#ffffff', 0.12)],
            [1, mix(wall, '#000000', 0.1)],
        ]),
    );
    const pose = random.pick([sitting, curled, loaf]);
    const x = w * random.between(0.4, 0.6);
    if (place === 'close') {
        const y = h * 0.6;
        s.rect(
            0,
            0,
            w,
            h,
            s.radial([
                [0, mix(cloth, '#ffffff', 0.35)],
                [1, mix(cloth, '#000000', 0.25)],
            ]),
        );
        s.ellipse(x, y + small * 0.42, small * 0.5, small * 0.34, mix(FUR, DARK, 0.35));
        return face(s, x, y, small * random.between(0.25, 0.3), random.chance(0.25));
    }
    if (place === 'sill') {
        const y = h * 0.78;
        pane(s, w * 0.12, h * 0.05, w * 0.76, y - h * 0.06);
        for (const left of [-0.05, 0.86])
            s.path(
                `M${n(left * w)} 0h${n(w * 0.19)}q${n(-w * 0.03)} ${n(h * 0.4)} 0 ${n(y)}h${n(-w * 0.19)}Z`,
                mix(cloth, '#ffffff', 0.35),
                'opacity="0.92"',
            );
        s.rect(0, y, w, h * 0.05, '#fbf8f1');
        s.rect(0, y + h * 0.05, w, h, mix(wall, '#000000', 0.14));
        for (let i = 0; i < 9; i++)
            s.rect(
                w * (0.14 + i * 0.08),
                y + h * 0.09,
                w * 0.05,
                h * 0.2,
                '#efebe2',
                `rx="${n(w * 0.02)}"`,
            );
        if (random.chance(0.7)) pot(s, w * random.pick([0.2, 0.8]), y + h * 0.01, small * 0.13);
        return pose(s, x, y + h * 0.015, small * 0.24);
    }
    if (place === 'sofa') {
        s.rect(0, h * 0.3, w, h, mix(cloth, '#000000', 0.12), `rx="${n(small * 0.08)}"`);
        for (const side of [0, 1])
            s.rect(
                w * (0.02 + side * 0.49),
                h * 0.36,
                w * 0.47,
                h * 0.42,
                s.linear([
                    [0, mix(cloth, '#ffffff', 0.15)],
                    [1, cloth],
                ]),
                `rx="${n(small * 0.06)}"`,
            );
        s.rect(
            0,
            h * 0.76,
            w,
            h * 0.3,
            s.linear([
                [0, mix(cloth, '#ffffff', 0.22)],
                [1, mix(cloth, '#000000', 0.2)],
            ]),
            `rx="${n(small * 0.04)}"`,
        );
        const other = random.pick(CLOTH);
        s.rect(
            w * random.pick([0.07, 0.72]),
            h * 0.46,
            small * 0.28,
            small * 0.28,
            other,
            `rx="${n(small * 0.05)}" transform="rotate(8 ${n(w * 0.2)} ${n(h * 0.5)})"`,
        );
        return pose(s, x, h * 0.83, small * 0.26);
    }
    const floor = h * 0.64;
    s.rect(
        0,
        floor,
        w,
        h - floor,
        s.linear([
            [0, '#b98a5c'],
            [1, '#8a603c'],
        ]),
    );
    for (let i = 0; i < 7; i++)
        s.line(
            `M0 ${n(floor + (h - floor) * (i / 7) ** 1.5)}H${w}`,
            '#6b4628',
            1.6,
            'opacity="0.55"',
        );
    if (random.chance(0.6)) pane(s, w * random.pick([0.08, 0.62]), h * 0.06, w * 0.28, h * 0.42);
    if (place === 'rug') {
        s.ellipse(x, h * 0.84, w * 0.42, h * 0.12, cloth);
        s.ellipse(
            x,
            h * 0.84,
            w * 0.36,
            h * 0.095,
            'none',
            `stroke="${mix(cloth, '#ffffff', 0.55)}" stroke-width="${n(small * 0.012)}"`,
        );
        return pose(s, x, h * 0.87, small * 0.26);
    }
    const z = small * 0.25;
    s.rect(x - z * 1.2, h * 0.88 - z * 0.9, z * 2.4, z * 0.4, '#8f6a43');
    sitting(s, x, h * 0.86, z, false);
    s.path(
        `M${n(x - z * 1.25)} ${n(h * 0.88 - z * 0.62)}H${n(x + z * 1.25)}L${n(x + z * 1.15)} ${n(h * 0.92)}H${n(x - z * 1.15)}Z`,
        s.linear([
            [0, '#cda272'],
            [1, '#b0834f'],
        ]),
    );
    s.rect(x - z * 0.18, h * 0.88 - z * 0.62, z * 0.36, z * 0.8, '#dcbc92', 'opacity="0.8"');
}

function plate(s: Sketch, x: number, y: number, r: number): void {
    s.ellipse(x + r * 0.06, y + r * 0.1, r * 1.03, r * 1.03, '#000000', 'opacity="0.22"');
    s.circle(
        x,
        y,
        r,
        s.radial([
            [0, '#ffffff'],
            [0.72, '#f7f5f0'],
            [0.78, '#e2ded5'],
            [1, '#fbfaf6'],
        ]),
    );
}

type Dish = (s: Sketch, x: number, y: number, r: number) => void;

const soup: Dish = (s, x, y, r) => {
    const { random } = s;
    plate(s, x, y, r);
    const color = random.pick(['#d9822b', '#b03a34', '#d9b45a', '#8fa35a', '#c9592f']);
    s.circle(
        x,
        y,
        r * 0.74,
        s.radial([
            [0, mix(color, '#ffffff', 0.2)],
            [1, color],
        ]),
    );
    s.path(
        lump(random, x - r * 0.12, y - r * 0.08, r * 0.2, r * 0.14),
        '#fffaf0',
        'opacity="0.92"',
    );
    for (let i = 0; i < 20; i++) {
        const [angle, far] = [random.next() * 6.28, r * 0.62 * Math.sqrt(random.next())];
        s.ellipse(
            x + Math.cos(angle) * far,
            y + Math.sin(angle) * far,
            r * 0.045,
            r * 0.018,
            random.pick(['#4f8a3f', '#6aa84f', '#2f6a34']),
            `transform="rotate(${n(angle * 57)} ${n(x + Math.cos(angle) * far)} ${n(y + Math.sin(angle) * far)})"`,
        );
    }
};

const pie: Dish = (s, x, y, r) => {
    const { random } = s;
    const fill = random.pick(['#a8283a', '#5a3a7a', '#d9902f', '#c4502a']);
    s.circle(x + r * 0.05, y + r * 0.09, r, '#000000', 'opacity="0.22"');
    s.circle(x, y, r, '#c9853f');
    for (let i = 0; i < 28; i++)
        s.circle(
            x + Math.cos((i / 28) * 6.283) * r * 0.93,
            y + Math.sin((i / 28) * 6.283) * r * 0.93,
            r * 0.09,
            i % 2 ? '#dda05a' : '#d08f48',
        );
    s.circle(x, y, r * 0.84, fill);
    const clip = s.clip(`<circle cx="${n(x)}" cy="${n(y)}" r="${n(r * 0.85)}"/>`);
    s.group(`clip-path="${clip}"`, () => {
        for (let i = -3; i <= 3; i++) {
            s.rect(x + i * r * 0.27 - r * 0.055, y - r, r * 0.11, r * 2, '#e0a862');
            s.rect(x - r, y + i * r * 0.27 - r * 0.055, r * 2, r * 0.11, '#d99b52');
        }
    });
};

const pancakes: Dish = (s, x, y, r) => {
    const { random } = s;
    plate(s, x, y, r);
    for (let i = 0; i < 5; i++)
        s.circle(
            x + random.between(-0.05, 0.05) * r,
            y - i * r * 0.03,
            r * 0.62,
            i % 2 ? '#e0a550' : '#c98a38',
            'stroke="#a86c26" stroke-width="2"',
        );
    s.path(lump(random, x, y - r * 0.12, r * 0.4, r * 0.34), '#f6dd9a', 'opacity="0.8"');
    const berry = random.pick(['#3f4a8a', '#c4283a', '#7a2f5a']);
    for (let i = 0; i < 15; i++)
        s.circle(
            x + random.between(-0.36, 0.36) * r,
            y - r * 0.12 + random.between(-0.32, 0.32) * r,
            r * 0.065,
            mix(berry, '#ffffff', random.next() * 0.2),
        );
    s.path(
        `M${n(x)} ${n(y - r * 0.12)}q${n(r * 0.2)} ${n(-r * 0.2)} ${n(r * 0.3)} 0q${n(-r * 0.14)} ${n(r * 0.12)} ${n(-r * 0.3)} 0Z`,
        '#5a9a4a',
    );
};

const pasta: Dish = (s, x, y, r) => {
    const { random } = s;
    plate(s, x, y, r);
    for (let i = 0; i < 46; i++) {
        const [angle, far] = [random.next() * 6.28, r * random.between(0.05, 0.34)];
        s.circle(
            x + Math.cos(angle) * far * 0.8,
            y + Math.sin(angle) * far * 0.8,
            r * random.between(0.1, 0.3),
            'none',
            `stroke="${random.pick(['#efcf7a', '#e5bd5c', '#f5dc98'])}" stroke-width="${n(r * 0.032)}"`,
        );
    }
    for (let i = 0; i < 9; i++)
        s.path(
            lump(
                random,
                x + random.between(-0.4, 0.4) * r,
                y + random.between(-0.4, 0.4) * r,
                r * 0.085,
                r * 0.07,
            ),
            random.pick(['#a8743f', '#d8483a', '#5a9a4a', '#8a5a34']),
        );
};

const salad: Dish = (s, x, y, r) => {
    const { random } = s;
    plate(s, x, y, r);
    for (let i = 0; i < 24; i++)
        s.path(
            lump(
                random,
                x + random.between(-0.45, 0.45) * r,
                y + random.between(-0.45, 0.45) * r,
                r * 0.17,
                r * 0.12,
            ),
            random.pick(['#6aa84f', '#8fc06a', '#4f8a3f', '#a9d07a']),
        );
    for (let i = 0; i < 8; i++) {
        const [cx, cy] = [x + random.between(-0.45, 0.45) * r, y + random.between(-0.45, 0.45) * r];
        s.circle(cx, cy, r * 0.11, '#d8392f');
        s.circle(cx, cy, r * 0.075, '#ee7a62');
    }
    for (let i = 0; i < 4; i++) {
        const [cx, cy] = [x + random.between(-0.4, 0.4) * r, y + random.between(-0.4, 0.4) * r];
        s.ellipse(cx, cy, r * 0.13, r * 0.1, '#ffffff');
        s.circle(cx, cy, r * 0.055, '#f2b632');
    }
};

const cake: Dish = (s, x, y, r) => {
    const { random } = s;
    plate(s, x, y, r);
    const cream = random.pick(['#fdf3e3', '#f6cfd6', '#6b4432', '#d9ead0']);
    s.circle(
        x,
        y,
        r * 0.68,
        s.radial([
            [0, mix(cream, '#ffffff', 0.25)],
            [1, mix(cream, '#7a5a3a', 0.18)],
        ]),
    );
    const top = random.pick(['#d8283a', '#3f4a8a', '#f2a32f']);
    for (let i = 0; i < 12; i++) {
        const [cx, cy] = [
            x + Math.cos((i / 12) * 6.283) * r * 0.54,
            y + Math.sin((i / 12) * 6.283) * r * 0.54,
        ];
        s.circle(cx, cy, r * 0.1, mix(cream, '#ffffff', 0.5));
        s.circle(cx, cy, r * 0.055, top);
    }
    s.path(
        `M${n(x)} ${n(y)}L${n(x + r * 0.72)} ${n(y - r * 0.2)}A${n(r * 0.74)} ${n(r * 0.74)} 0 0 1 ${n(x + r * 0.6)} ${n(y + r * 0.42)}Z`,
        '#f7f5f0',
    );
};

export function food(s: Sketch): void {
    const { random, w, h } = s;
    const small = Math.min(w, h);
    const table = random.pick(['#a9774a', '#6e4a34', '#d9c3a0', '#54646e', '#e9e3d8', '#8a5a3c']);
    s.rect(0, 0, w, h, table);
    const planks = random.int(5, 8);
    for (let i = 0; i < planks; i++) {
        s.rect(
            0,
            (i / planks) * h,
            w,
            h / planks - 2,
            mix(table, random.pick(['#ffffff', '#000000']), random.between(0.02, 0.09)),
        );
        for (let k = 0; k < 4; k++)
            s.line(
                `M${n(random.next() * w)} ${n(((i + random.between(0.2, 0.8)) / planks) * h)}q${n(w * 0.1)} ${n(random.between(-6, 6))} ${n(w * 0.25)} 0`,
                mix(table, '#000000', 0.2),
                1.4,
                'opacity="0.5"',
            );
    }
    const cloth = random.pick(CLOTH);
    const [x, y] = [w * random.between(0.42, 0.58), h * random.between(0.45, 0.56)];
    const r = small * random.between(0.32, 0.38);
    if (random.chance(0.6)) {
        s.group(`transform="rotate(${random.int(-14, 14)} ${n(x)} ${n(y)})"`, () => {
            s.rect(x - r * 1.35, y - r * 0.85, r * 2.7, r * 1.95, mix(cloth, '#ffffff', 0.25));
            for (let i = 0; i < 9; i++)
                s.rect(
                    x - r * 1.35 + i * r * 0.32,
                    y - r * 0.85,
                    r * 0.06,
                    r * 1.95,
                    mix(cloth, '#ffffff', 0.6),
                );
        });
    }
    random.pick([soup, pie, pancakes, pasta, salad, cake, soup])(s, x, y, r);
    const side = random.pick([-1, 1]);
    const metal = '#d9dde0';
    const fx = x - side * r * 1.22;
    s.line(`M${n(fx)} ${n(y + r * 0.75)}V${n(y - r * 0.2)}`, metal, r * 0.05);
    for (const dx of [-0.07, 0, 0.07])
        s.line(`M${n(fx + dx * r)} ${n(y - r * 0.2)}V${n(y - r * 0.55)}`, metal, r * 0.025);
    s.line(`M${n(fx - r * 0.07)} ${n(y - r * 0.2)}h${n(r * 0.14)}`, metal, r * 0.03);
    // A cup of tea or coffee
    const [cx, cy, c] = [
        Math.min(w - r * 0.3, Math.max(r * 0.3, x + side * r * 1.32)),
        y - r * 0.68,
        r * 0.31,
    ];
    s.circle(cx + c * 0.12, cy + c * 0.18, c * 1.35, '#000000', 'opacity="0.18"');
    s.circle(cx, cy, c * 1.35, mix(cloth, '#ffffff', 0.65));
    s.circle(cx, cy, c, mix(cloth, '#ffffff', 0.35));
    s.circle(cx, cy, c * 0.84, random.pick(['#5a3a24', '#b5702c', '#8a5a34']));
    if (random.chance(0.6))
        s.path(
            `M${n(cx)} ${n(cy + c * 0.45)}C${n(cx - c * 0.8)} ${n(cy - c * 0.15)} ${n(cx - c * 0.3)} ${n(cy - c * 0.6)} ${n(cx)} ${n(cy - c * 0.18)}C${n(cx + c * 0.3)} ${n(cy - c * 0.6)} ${n(cx + c * 0.8)} ${n(cy - c * 0.15)} ${n(cx)} ${n(cy + c * 0.45)}Z`,
            '#f3e0c4',
            'opacity="0.9"',
        );
}

export function plant(s: Sketch): void {
    const { random, w, h } = s;
    const wall = random.pick(WALLS);
    s.rect(
        0,
        0,
        w,
        h,
        s.linear([
            [0, mix(wall, '#ffffff', 0.25)],
            [1, wall],
        ]),
    );
    pane(s, w * 0.08, h * 0.04, w * 0.84, h * 0.66);
    s.rect(0, h * 0.78, w, h * 0.05, '#fbf8f1');
    s.rect(0, h * 0.83, w, h * 0.2, mix(wall, '#000000', 0.15));
    const small = Math.min(w, h);
    pot(s, w * 0.5, h * 0.8, small * 0.3);
    for (const x of [0.16, 0.84]) if (random.chance(0.6)) pot(s, w * x, h * 0.8, small * 0.13);
}

export function room(s: Sketch): void {
    const { random, w, h } = s;
    const wall = random.pick(WALLS);
    const floor = h * random.between(0.7, 0.77);
    const small = Math.min(w, h);
    s.rect(
        0,
        0,
        w,
        floor,
        s.linear([
            [0, mix(wall, '#ffffff', 0.1)],
            [1, mix(wall, '#000000', 0.06)],
        ]),
    );
    s.rect(
        0,
        floor,
        w,
        h - floor,
        s.linear([
            [0, '#b98a5c'],
            [1, '#8f653f'],
        ]),
    );
    for (let i = 0; i < 6; i++)
        s.line(
            `M0 ${n(floor + (h - floor) * (i / 6) ** 1.6)}H${w}`,
            '#6b4628',
            1.6,
            'opacity="0.5"',
        );
    s.rect(0, floor - h * 0.018, w, h * 0.02, '#faf7f0');
    const left = random.chance(0.5);
    const wx = left ? w * 0.08 : w * 0.6;
    pane(s, wx, h * 0.12, w * 0.32, h * 0.4);
    if (s.light === 'day' || s.light === 'dawn')
        s.path(
            `M${n(wx)} ${n(floor)}h${n(w * 0.32)}l${n(w * 0.1)} ${n(h - floor)}h${n(-w * 0.36)}Z`,
            '#fff3cf',
            'opacity="0.3"',
        );
    const kind = random.next();
    const other = left ? w * 0.7 : w * 0.28;
    if (kind < 0.35) {
        // Boxes of the move
        const tops = [0, 0, 0].map(() => floor + h * random.between(0.08, 0.16));
        for (let i = 0; i < random.int(5, 9); i++) {
            const size = small * random.between(0.15, 0.22);
            const column = i % 3;
            const [x, y] = [
                other + (column - 1) * small * 0.23 - size / 2,
                tops[column]! - size * 0.8,
            ];
            tops[column] = y;
            const card = random.pick(['#c99a66', '#b98a57', '#d6ac7a']);
            s.rect(x, y, size, size * 0.8, card, 'stroke="#7f5a34" stroke-width="2"');
            s.rect(x + size * 0.42, y, size * 0.16, size * 0.8, '#e6cda6', 'opacity="0.8"');
        }
    } else {
        const cloth = random.pick(CLOTH);
        const [x, y, z] = [other, floor + h * 0.08, w * 0.4];
        s.ellipse(w / 2, h * 0.93, w * 0.36, h * 0.05, mix(random.pick(CLOTH), '#ffffff', 0.3));
        s.rect(
            x - z / 2,
            y - z * 0.4,
            z,
            z * 0.32,
            mix(cloth, '#000000', 0.1),
            `rx="${n(z * 0.05)}"`,
        );
        s.rect(x - z * 0.46, y - z * 0.2, z * 0.92, z * 0.17, cloth, `rx="${n(z * 0.03)}"`);
        for (const side of [-1, 1])
            s.rect(
                x + side * z * 0.49 - z * 0.05,
                y - z * 0.28,
                z * 0.1,
                z * 0.26,
                mix(cloth, '#ffffff', 0.08),
                `rx="${n(z * 0.04)}"`,
            );
        for (const side of [-0.3, 0.16])
            s.rect(
                x + side * z,
                y - z * 0.3,
                z * 0.15,
                z * 0.15,
                random.pick(CLOTH),
                `rx="6" transform="rotate(${random.int(-14, 14)} ${n(x + side * z)} ${n(y - z * 0.25)})"`,
            );
        for (let i = 0; i < 3; i++) {
            const [fx, size] = [x - z * 0.34 + i * z * 0.25, z * random.between(0.13, 0.19)];
            s.rect(
                fx,
                h * 0.16 + random.between(0, 0.05) * h,
                size,
                size * 1.25,
                '#f8f5ee',
                'stroke="#5a4a3a" stroke-width="4"',
            );
            s.circle(
                fx + size / 2,
                h * 0.2 + size * 0.6,
                size * 0.25,
                random.pick(CLOTH),
                'opacity="0.8"',
            );
        }
    }
    const lamp = left ? w * 0.94 : w * 0.06;
    if (s.light === 'night' || s.light === 'sunset')
        s.glow(lamp, h * 0.4, small * 0.5, '#ffe0a0', 0.6);
    s.line(`M${n(lamp)} ${n(floor + h * 0.05)}V${n(h * 0.4)}`, '#4a4a4a', small * 0.012);
    s.path(
        `M${n(lamp - small * 0.07)} ${n(h * 0.42)}l${n(small * 0.03)} ${n(-small * 0.13)}h${n(small * 0.08)}l${n(small * 0.03)} ${n(small * 0.13)}Z`,
        '#f6e3b4',
    );
    pot(s, w * (left ? 0.46 : 0.54), floor + h * 0.05, small * 0.13);
}

/** A small picture for the list of gifts. */
export function gift(s: Sketch): void {
    const { random, w } = s;
    const [soft, main] = random.pick([
        ['#fde8e4', '#e2574c'],
        ['#e4eefb', '#4a7fc0'],
        ['#fdf1d2', '#e0a12f'],
        ['#e6f4e2', '#5a9a4a'],
        ['#f1e6f8', '#8a5fc0'],
    ] as const);
    const c = w / 2;
    s.circle(
        c,
        c,
        w * 0.47,
        s.radial([
            [0, '#ffffff'],
            [1, soft],
        ]),
    );
    const kind = random.int(0, 6);
    const deep = mix(main, '#000000', 0.2);
    if (kind === 0) {
        s.path(
            `M${n(c)} ${n(w * 0.78)}C${n(w * 0.08)} ${n(w * 0.5)} ${n(w * 0.26)} ${n(w * 0.16)} ${n(c)} ${n(w * 0.38)}C${n(w * 0.74)} ${n(w * 0.16)} ${n(w * 0.92)} ${n(w * 0.5)} ${n(c)} ${n(w * 0.78)}Z`,
            main,
        );
        s.ellipse(
            w * 0.36,
            w * 0.38,
            w * 0.06,
            w * 0.035,
            '#ffffff',
            'opacity="0.6" transform="rotate(-35 92 97)"',
        );
    } else if (kind === 1) {
        s.rect(w * 0.24, w * 0.42, w * 0.52, w * 0.36, main, 'rx="6"');
        s.rect(w * 0.2, w * 0.34, w * 0.6, w * 0.12, deep, 'rx="6"');
        s.rect(w * 0.45, w * 0.34, w * 0.1, w * 0.44, '#fff2cf');
        for (const side of [-1, 1])
            s.ellipse(
                c + side * w * 0.1,
                w * 0.28,
                w * 0.1,
                w * 0.055,
                'none',
                `stroke="#f2c14e" stroke-width="8" transform="rotate(${side * -25} ${n(c)} ${n(w * 0.3)})"`,
            );
    } else if (kind === 2) {
        s.rect(w * 0.22, w * 0.5, w * 0.56, w * 0.26, '#fbe3c4', 'rx="8"');
        s.path(
            `M${n(w * 0.22)} ${n(w * 0.52)}q${n(w * 0.07)} ${n(w * 0.12)} ${n(w * 0.14)} 0q${n(w * 0.07)} ${n(w * 0.12)} ${n(w * 0.14)} 0q${n(w * 0.07)} ${n(w * 0.12)} ${n(w * 0.14)} 0q${n(w * 0.07)} ${n(w * 0.12)} ${n(w * 0.14)} 0V${n(w * 0.46)}H${n(w * 0.22)}Z`,
            main,
        );
        for (const dx of [0.36, 0.5, 0.64]) {
            s.rect(w * dx - 4, w * 0.32, 8, w * 0.15, '#4a7fc0', 'rx="3"');
            s.ellipse(w * dx, w * 0.28, 6, 11, '#f7b733');
        }
    } else if (kind === 3) {
        for (const [dx, dy, color] of [
            [-0.16, 0.02, main],
            [0.15, 0, deep],
            [0, -0.1, '#f2c14e'],
        ] as const) {
            s.line(
                `M${n(c + dx * w)} ${n(w * (0.5 + dy))}Q${n(c + dx * w * 0.5)} ${n(w * 0.68)} ${n(c)} ${n(w * 0.84)}`,
                '#8a8f98',
                3,
            );
            s.ellipse(c + dx * w, w * (0.38 + dy), w * 0.12, w * 0.15, color);
        }
    } else if (kind === 4) {
        for (let i = 0; i < 7; i++) {
            const angle = (i / 7) * 360;
            s.ellipse(
                c,
                w * 0.3,
                w * 0.09,
                w * 0.15,
                main,
                `transform="rotate(${n(angle)} ${n(c)} ${n(w * 0.45)})"`,
            );
        }
        s.circle(c, w * 0.45, w * 0.09, '#f2c14e');
        s.line(`M${n(c)} ${n(w * 0.7)}V${n(w * 0.88)}`, '#5a9a4a', 9);
    } else if (kind === 5) {
        s.path(
            `M${n(w * 0.26)} ${n(w * 0.4)}H${n(w * 0.68)}V${n(w * 0.6)}Q${n(w * 0.66)} ${n(w * 0.78)} ${n(w * 0.47)} ${n(w * 0.78)}Q${n(w * 0.28)} ${n(w * 0.78)} ${n(w * 0.26)} ${n(w * 0.6)}Z`,
            main,
        );
        s.path(
            `M${n(w * 0.68)} ${n(w * 0.45)}q${n(w * 0.16)} 0 ${n(w * 0.12)} ${n(w * 0.14)}q${n(-w * 0.03)} ${n(w * 0.08)} ${n(-w * 0.13)} ${n(w * 0.07)}`,
            'none',
            `stroke="${main}" stroke-width="11"`,
        );
        for (const dx of [0.38, 0.48, 0.58])
            s.line(`M${n(w * dx)} ${n(w * 0.34)}q8 -14 0 -26q-8 -12 0 -22`, '#b9bec6', 4);
    } else face(s, c, w * 0.52, w * 0.27, false);
}
