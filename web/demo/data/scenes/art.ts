import { hills, mix, n, type Sketch } from './sketch.ts';

const PALETTES = [
    ['#f3e9d8', '#d9573c', '#f0ab3c', '#2f5d6b', '#1f2f3a'],
    ['#eef0e4', '#e0776b', '#f5c66a', '#4f8f86', '#2a3d4a'],
    ['#1f2a40', '#f2a65a', '#ee6c5a', '#7fb7be', '#f6ead0'],
    ['#f7e4d4', '#8a4f7d', '#e98a6b', '#f3c969', '#33324f'],
    ['#dfe8e6', '#3a6ea5', '#f2b134', '#e4572e', '#25303b'],
    ['#24352f', '#e9c46a', '#8ab17d', '#e76f51', '#f4efe0'],
] as const;

type Palette = readonly string[];

function circles(s: Sketch, colors: Palette): void {
    const { random, w, h } = s;
    const cell = Math.min(w, h) / random.int(3, 5);
    for (let x = 0; x < w; x += cell)
        for (let y = 0; y < h; y += cell) {
            const [a, b] = random.shuffle(colors) as [string, string];
            s.rect(x, y, cell + 1, cell + 1, a);
            const turn = random.int(0, 3) * 90;
            const [cx, cy] = [x + cell / 2, y + cell / 2];
            s.group(`transform="rotate(${turn} ${n(cx)} ${n(cy)})"`, () => {
                const kind = random.int(0, 3);
                if (kind === 0) s.circle(cx, cy, cell * 0.38, b);
                else if (kind === 1)
                    s.path(
                        `M${n(x)} ${n(y)}h${n(cell)}A${n(cell)} ${n(cell)} 0 0 1 ${n(x)} ${n(y + cell)}Z`,
                        b,
                    );
                else if (kind === 2)
                    s.path(
                        `M${n(x)} ${n(cy)}A${n(cell / 2)} ${n(cell / 2)} 0 0 1 ${n(x + cell)} ${n(cy)}Z`,
                        b,
                    );
                else s.path(`M${n(x)} ${n(y)}h${n(cell)}l${n(-cell)} ${n(cell)}Z`, b);
            });
        }
}

function waves(s: Sketch, colors: Palette): void {
    const { random, w, h } = s;
    s.rect(0, 0, w, h, colors[0]!);
    s.circle(
        w * random.between(0.3, 0.7),
        h * 0.32,
        Math.min(w, h) * random.between(0.14, 0.24),
        colors[2]!,
    );
    for (let i = 0; i < 7; i++)
        s.path(
            hills(s, h * (0.36 + i * 0.09), h * 0.13, 0.28),
            mix(colors[1 + (i % 4)]!, colors[0]!, 0.08 + (i % 3) * 0.09),
        );
}

function owl(s: Sketch, colors: Palette): void {
    const { random, w, h } = s;
    const [ground, body, accent, wing, dark] = colors as [string, string, string, string, string];
    s.rect(0, 0, w, h, ground);
    s.circle(w * 0.5, h * 0.44, Math.min(w, h) * 0.42, mix(ground, accent, 0.35));
    const [x, z] = [w / 2, Math.min(w, h) * 0.3];
    const y = h * 0.52;
    for (const side of [-1, 1])
        s.path(
            `M${n(x + side * z * 0.25)} ${n(y - z * 0.8)}L${n(x + side * z * 0.78)} ${n(y - z * 1.4)}L${n(x + side * z * 0.85)} ${n(y - z * 0.5)}Z`,
            body,
        );
    s.ellipse(x, y + z * 0.1, z * 0.95, z * 1.12, body);
    for (const side of [-1, 1])
        s.ellipse(
            x + side * z * 0.85,
            y + z * 0.25,
            z * 0.28,
            z * 0.75,
            wing,
            `transform="rotate(${side * -14} ${n(x)} ${n(y)})"`,
        );
    for (let row = 0; row < 4; row++)
        for (let i = 0; i <= 3 - (row % 2); i++)
            s.path(
                `M${n(x - z * 0.48 + (i + (row % 2) / 2) * z * 0.3 - z * 0.14)} ${n(y + z * (0.2 + row * 0.2))}a${n(z * 0.14)} ${n(z * 0.15)} 0 0 0 ${n(z * 0.28)} 0Z`,
                mix(accent, ground, 0.3),
            );
    for (const side of [-1, 1]) {
        s.circle(x + side * z * 0.36, y - z * 0.4, z * 0.35, mix(ground, '#ffffff', 0.6));
        s.circle(x + side * z * 0.36, y - z * 0.4, z * 0.2, accent);
        s.circle(x + side * z * 0.36, y - z * 0.4, z * 0.1, dark);
    }
    s.path(
        `M${n(x - z * 0.1)} ${n(y - z * 0.26)}h${n(z * 0.2)}l${n(-z * 0.1)} ${n(z * 0.24)}Z`,
        accent,
    );
    s.line(
        `M${n(w * 0.12)} ${n(y + z * 1.22)}Q${n(x)} ${n(y + z * 1.12)} ${n(w * 0.9)} ${n(y + z * 1.26)}`,
        dark,
        z * 0.12,
    );
    for (let i = 0; i < 9; i++)
        s.ellipse(
            w * random.between(0.12, 0.9),
            y + z * random.between(1.05, 1.4),
            z * 0.13,
            z * 0.06,
            wing,
            `transform="rotate(${random.int(-40, 40)} ${n(x)} ${n(y + z)})"`,
        );
}

function leaves(s: Sketch, colors: Palette): void {
    const { random, w, h } = s;
    s.rect(0, 0, w, h, colors[0]!);
    const small = Math.min(w, h);
    for (let i = 0; i < 15; i++) {
        const [x, y, z] = [
            random.next() * w,
            random.next() * h,
            small * random.between(0.15, 0.32),
        ];
        const color = colors[random.int(1, 4)]!;
        s.group(`transform="rotate(${random.int(0, 359)} ${n(x)} ${n(y)})"`, () => {
            s.path(
                `M${n(x)} ${n(y - z)}Q${n(x + z * 0.6)} ${n(y)} ${n(x)} ${n(y + z)}Q${n(x - z * 0.6)} ${n(y)} ${n(x)} ${n(y - z)}Z`,
                color,
                'opacity="0.92"',
            );
            s.line(`M${n(x)} ${n(y - z * 0.9)}V${n(y + z * 1.2)}`, colors[0]!, z * 0.03);
            for (let k = -3; k < 4; k++)
                s.line(
                    `M${n(x)} ${n(y + k * z * 0.22)}l${n(z * 0.2)} ${n(-z * 0.14)}M${n(x)} ${n(y + k * z * 0.22)}l${n(-z * 0.2)} ${n(-z * 0.14)}`,
                    colors[0]!,
                    z * 0.018,
                );
        });
    }
}

function rays(s: Sketch, colors: Palette): void {
    const { random, w, h } = s;
    const [x, y] = [w * random.between(0.3, 0.7), h * random.between(0.55, 0.8)];
    const count = random.int(9, 16) * 2;
    s.rect(0, 0, w, h, colors[0]!);
    const far = w + h;
    for (let i = 0; i < count; i += 2) {
        const [a, b] = [(i / count) * 6.2832, ((i + 1) / count) * 6.2832];
        s.path(
            `M${n(x)} ${n(y)}L${n(x + Math.cos(a) * far)} ${n(y + Math.sin(a) * far)}L${n(x + Math.cos(b) * far)} ${n(y + Math.sin(b) * far)}Z`,
            colors[2]!,
            'opacity="0.55"',
        );
    }
    for (const [i, r] of [0.36, 0.28, 0.2, 0.11].entries())
        s.circle(x, y, Math.min(w, h) * r, colors[[1, 3, 2, 4][i]!]!);
    s.path(hills(s, h * 0.76, h * 0.12, 0.3), colors[4]!);
}

/** Work of Рита, and prints: owls, leaves and geometry. */
export function poster(s: Sketch): void {
    const colors = s.random.pick(PALETTES);
    s.random.pick([circles, waves, owl, leaves, rays, owl])(s, colors);
}

/** A program with an error in it. Bars stand for the text. */
export function screen(s: Sketch): void {
    const { random, w, h } = s;
    const dark = random.chance(0.35);
    const [page, card, line, text] = dark
        ? ['#1b2028', '#262d38', '#39424f', '#8b97a6']
        : ['#eef1f5', '#ffffff', '#dfe4ea', '#a4aeba'];
    const main = random.pick(['#3f7fd0', '#2f9a86', '#7a5fc0', '#d9803a']);
    const bar = (x: number, y: number, wide: number, color = text!, tall = 0.014) =>
        s.rect(x * w, y * h, wide * w, tall * h, color, `rx="${n(tall * h * 0.5)}"`);
    s.rect(0, 0, w, h, page!);
    s.rect(0, 0, w, h * 0.075, main);
    s.circle(w * 0.03, h * 0.037, h * 0.017, '#ffffff');
    for (const [i, wide] of [0.09, 0.07, 0.1].entries())
        bar(0.07 + i * 0.13, 0.03, wide, '#ffffff');
    s.rect(0, h * 0.075, w * 0.19, h, card!);
    for (let i = 0; i < 8; i++) {
        if (i === 2)
            s.rect(
                w * 0.01,
                h * (0.105 + i * 0.07),
                w * 0.17,
                h * 0.052,
                mix(card!, main, 0.2),
                'rx="6"',
            );
        s.circle(w * 0.03, h * (0.131 + i * 0.07), h * 0.01, i === 2 ? main : text!);
        bar(0.05, 0.124 + i * 0.07, random.between(0.05, 0.11), i === 2 ? main : text);
    }
    bar(0.22, 0.115, 0.2, dark ? '#d5dbe3' : '#4a5563', 0.026);
    const kind = random.int(0, 2);
    s.rect(
        w * 0.22,
        h * 0.18,
        w * 0.75,
        h * 0.72,
        card!,
        `rx="10" stroke="${line}" stroke-width="1.5"`,
    );
    if (kind === 0) {
        for (let row = 0; row < 10; row++) {
            const y = 0.215 + row * 0.066;
            if (row) s.rect(w * 0.22, h * (y - 0.026), w * 0.75, 1.5, line!);
            const wrong = row === 4;
            if (wrong)
                s.rect(
                    w * 0.221,
                    h * (y - 0.024),
                    w * 0.748,
                    h * 0.063,
                    '#e2574c',
                    'opacity="0.16"',
                );
            for (let column = 0; column < 5; column++)
                bar(
                    0.24 + column * 0.15,
                    y,
                    random.between(0.04, 0.11),
                    wrong ? '#e2574c' : row ? text : dark ? '#d5dbe3' : '#4a5563',
                );
        }
    } else if (kind === 1) {
        for (let i = 0; i < 13; i++) {
            const tall = random.between(0.08, 0.46) * h;
            s.rect(
                w * (0.25 + i * 0.053),
                h * 0.84 - tall,
                w * 0.034,
                tall,
                i === 9 ? '#e2574c' : mix(main, card!, random.next() * 0.35),
                'rx="4"',
            );
        }
        for (let i = 0; i < 5; i++) s.rect(w * 0.24, h * (0.36 + i * 0.12), w * 0.71, 1.2, line!);
    } else {
        for (let i = 0; i < 5; i++) {
            bar(0.25, 0.22 + i * 0.12, random.between(0.06, 0.14));
            s.rect(
                w * 0.25,
                h * (0.245 + i * 0.12),
                w * 0.48,
                h * 0.052,
                page!,
                `rx="7" stroke="${i === 3 ? '#e2574c' : line}" stroke-width="2"`,
            );
            bar(0.265, 0.264 + i * 0.12, random.between(0.08, 0.3), dark ? '#d5dbe3' : '#5a6573');
            if (i === 3) bar(0.25, 0.305 + i * 0.12, 0.22, '#e2574c', 0.01);
        }
        s.rect(w * 0.79, h * 0.82, w * 0.14, h * 0.052, main, 'rx="8"');
        bar(0.83, 0.84, 0.06, '#ffffff');
    }
    if (random.chance(0.6)) {
        const [x, y, wide, tall] = [w * 0.36, h * 0.36, w * 0.4, h * 0.27];
        s.rect(x - 6, y + 8, wide + 12, tall + 6, '#000000', 'opacity="0.2" rx="14"');
        s.rect(x, y, wide, tall, card!, `rx="12" stroke="${line}" stroke-width="2"`);
        s.circle(x + wide * 0.12, y + tall * 0.3, tall * 0.13, '#e2574c');
        s.rect(x + wide * 0.12 - 3, y + tall * 0.21, 6, tall * 0.1, '#ffffff');
        s.circle(x + wide * 0.12, y + tall * 0.37, 4, '#ffffff');
        for (const [i, share] of [0.45, 0.6, 0.35].entries())
            s.rect(
                x + wide * 0.24,
                y + tall * (0.2 + i * 0.14),
                wide * share,
                h * 0.014,
                i ? text! : '#e2574c',
                'rx="5"',
            );
        s.rect(x + wide * 0.66, y + tall * 0.7, wide * 0.27, tall * 0.18, main, 'rx="7"');
    }
}
