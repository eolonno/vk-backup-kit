import type { Random } from '../random.ts';
import { birds, drawSky, falling, fir, hills, lump, mix, n, stars, type Sketch } from './sketch.ts';

/** One row of houses. Windows are lit when it gets dark. */
function houses(
    s: Sketch,
    base: number,
    tallest: number,
    color: string,
    lit: number,
    windows: boolean,
): void {
    const { random, w } = s;
    for (let x = -w * 0.02; x < w;) {
        const wide = w * random.between(0.045, 0.11);
        const tall = tallest * random.between(0.35, 1);
        const wall = mix(
            color,
            random.pick(['#c98a6a', '#e0c08a', '#8fa9b8', '#ffffff']),
            windows ? 0.24 : 0.08,
        );
        const top = base - tall;
        s.rect(x, top, wide + 1, s.h - top, wall);
        const roof = random.next();
        if (roof < 0.35)
            s.path(
                `M${n(x - 2)} ${n(top + 1)}L${n(x + wide / 2)} ${n(top - wide * 0.35)}L${n(x + wide + 2)} ${n(top + 1)}Z`,
                mix(wall, '#5a2f28', 0.45),
            );
        else if (roof < 0.5)
            s.line(`M${n(x + wide / 2)} ${n(top)}v${n(-tallest * 0.16)}`, wall, w * 0.002);
        else if (roof < 0.62)
            s.path(
                `M${n(x + wide * 0.2)} ${n(top + 1)}A${n(wide * 0.3)} ${n(wide * 0.3)} 0 0 1 ${n(x + wide * 0.8)} ${n(top + 1)}Z`,
                mix(wall, '#3f6f6a', 0.4),
            );
        if (windows) {
            const columns = Math.max(2, Math.floor(wide / (w * 0.016)));
            const size = wide / (columns * 1.9);
            for (let row = 0; row * size * 2.3 < tall - size * 2; row++)
                for (let column = 0; column < columns; column++) {
                    const on = random.chance(lit);
                    s.rect(
                        x + (column + 0.5) * (wide / columns) - size / 2,
                        top + size * (1 + row * 2.3),
                        size,
                        size * 1.35,
                        on
                            ? random.pick(['#ffd98a', '#ffe7b0', '#ffc46b'])
                            : mix(wall, '#22303c', 0.38),
                        'opacity="0.92"',
                    );
                }
        }
        x += wide;
    }
}

export function city(s: Sketch): void {
    const { random, w, h } = s;
    const river = random.chance(0.6);
    const base = h * (river ? random.between(0.62, 0.7) : 0.86);
    const air = drawSky(s, base, 5);
    const lit = { dawn: 0.2, day: 0.03, grey: 0.15, sunset: 0.4, night: 0.55 }[s.light];
    const near = s.light === 'day' || s.light === 'grey' ? '#7d8b95' : air.shade;
    houses(s, base, h * 0.42, mix(air.horizon, near, 0.32), 0, false);
    houses(s, base, h * 0.32, mix(air.horizon, near, 0.6), lit * 0.8, true);
    houses(s, base + h * 0.02, h * 0.22, mix(air.horizon, near, 0.92), lit, true);
    if (river) {
        const deep = mix(air.stops[0]![1], '#12283a', 0.45);
        s.rect(
            0,
            base,
            w,
            h - base,
            s.between(base, h, [
                [0, mix(air.horizon, deep, 0.35)],
                [1, deep],
            ]),
        );
        for (let i = 0; i < 120; i++) {
            const depth = random.next();
            const color = random.chance(lit + 0.1) ? '#ffd98a' : '#ffffff';
            s.ellipse(
                random.next() * w + Math.sin(s.t * 2 + i) * 4,
                base + depth * (h - base),
                w * (0.008 + depth * 0.03),
                h * 0.0016,
                color,
                `opacity="${n(0.15 + random.next() * 0.3)}"`,
            );
        }
        // A bridge with arches
        const stone = mix('#6d5c55', air.shade, s.light === 'day' ? 0.15 : 0.55);
        const [y, span] = [base + h * 0.045, w / random.int(4, 6)];
        const arches = Array.from(
            { length: Math.ceil(w / span) },
            (_, i) =>
                `M${n(i * span + span * 0.1)} ${n(y + h * 0.13)}A${n(span * 0.4)} ${n(h * 0.09)} 0 0 1 ${n(i * span + span * 0.9)} ${n(y + h * 0.13)}Z`,
        );
        s.path(
            `M0 ${n(y)}H${w}V${n(y + h * 0.13)}H0Z${arches.join('')}`,
            stone,
            'fill-rule="evenodd"',
        );
        s.rect(0, y - h * 0.012, w, h * 0.014, mix(stone, '#ffffff', 0.18));
        for (let i = 0; i < 9; i++) {
            const x = ((i + 0.5) / 9) * w;
            s.line(`M${n(x)} ${n(y)}v${n(-h * 0.06)}`, stone, w * 0.003);
            if (lit > 0.15) s.glow(x, y - h * 0.065, h * 0.05, '#ffd98a', 0.8);
            s.circle(x, y - h * 0.065, w * 0.004, '#ffe9b8');
        }
        tram(s, (random.between(0.1, 0.6) * w + s.t * w * 0.05) % w, y - h * 0.012, h * 0.055);
    } else {
        s.rect(0, h * 0.86, w, h * 0.14, mix('#59616b', air.shade, 0.4));
        s.rect(0, h * 0.86, w, h * 0.022, mix('#a8a49c', air.shade, 0.35));
        for (const y of [0.925, 0.95]) s.rect(0, h * y, w, h * 0.003, '#c9ced2', 'opacity="0.6"');
        tram(s, (random.between(0.1, 0.55) * w + s.t * w * 0.05) % w, h * 0.945, h * 0.11);
        for (let i = 0; i < 4; i++) {
            const x = random.next() * w;
            s.line(`M${n(x)} ${n(h * 0.88)}v${n(-h * 0.1)}`, '#4a3a2e', w * 0.006);
            if (s.season !== 'winter')
                s.path(
                    lump(random, x, h * 0.74, h * 0.055, h * 0.07),
                    mix(
                        { spring: '#8fb873', summer: '#4b8148', autumn: '#d08a35' }[s.season],
                        air.shade,
                        0.3,
                    ),
                );
        }
    }
    if (s.season === 'winter') falling(s, 70, ['#ffffff'], 2.4);
    else birds(s, random.int(0, 5), air.shade, base * 0.7);
}

function tram(s: Sketch, x: number, y: number, size: number): void {
    const color = s.random.pick(['#c8483c', '#d99a2e', '#2f7f86']);
    s.line(
        `M${n(x + size)} ${n(y - size)}l${n(size * 0.3)} ${n(-size * 0.45)}`,
        '#2d333a',
        size * 0.05,
    );
    s.rect(x, y - size, size * 2.6, size * 0.9, color, `rx="${n(size * 0.14)}"`);
    s.rect(x, y - size * 0.45, size * 2.6, size * 0.12, '#f6ead2');
    for (let i = 0; i < 5; i++)
        s.rect(
            x + size * (0.14 + i * 0.49),
            y - size * 0.85,
            size * 0.36,
            size * 0.34,
            s.light === 'day' || s.light === 'grey' ? '#cfe4ee' : '#ffe9b0',
            'rx="2"',
        );
    for (const dx of [0.5, 2.1]) s.circle(x + size * dx, y - size * 0.05, size * 0.13, '#22272d');
}

export function night(s: Sketch): void {
    const { random, w, h } = s;
    s.rect(
        0,
        0,
        w,
        h,
        s.linear([
            [0, '#050a20'],
            [0.6, random.pick(['#16265a', '#1d2350', '#123050'])],
            [1, random.pick(['#3b4a80', '#5a4a78', '#2f5a78'])],
        ]),
    );
    // The Milky Way
    const angle = random.between(-50, -20);
    s.group(`transform="rotate(${n(angle)} ${w / 2} ${h / 2})"`, () => {
        for (let i = 0; i < 16; i++)
            s.ellipse(
                (i / 15) * w,
                h * 0.42 + random.between(-0.05, 0.05) * h,
                w * 0.13,
                h * random.between(0.05, 0.12),
                s.radial([
                    [0, '#b9b6e8', 0.16],
                    [1, '#b9b6e8', 0],
                ]),
            );
        for (let i = 0; i < 160; i++)
            s.circle(
                random.next() * w,
                h * 0.42 + random.between(-1, 1) * random.next() * h * 0.13,
                random.between(0.4, 1.1) * (w / 1000),
                '#ffffff',
                'opacity="0.7"',
            );
    });
    stars(s, h * 0.9);
    if (random.chance(0.6)) {
        const [x, y, r] = [
            w * random.between(0.2, 0.8),
            h * random.between(0.16, 0.35),
            Math.min(w, h) * random.between(0.045, 0.09),
        ];
        s.glow(x, y, r * 5, '#fff3d0', 0.4);
        const crescent = random.chance(0.4);
        if (crescent)
            s.path(
                `M${n(x)} ${n(y - r)}A${n(r)} ${n(r)} 0 1 0 ${n(x + r)} ${n(y + r * 0.2)}A${n(r * 0.86)} ${n(r * 0.86)} 0 0 1 ${n(x)} ${n(y - r)}Z`,
                '#fbf3dc',
            );
        else s.circle(x, y, r, '#fbf3dc');
        for (let i = 0; i < (crescent ? 0 : 6); i++)
            s.circle(
                x + random.between(-0.6, 0.6) * r,
                y + random.between(-0.6, 0.6) * r,
                r * random.between(0.06, 0.2),
                '#dccfae',
                'opacity="0.55"',
            );
    }
    const dark = '#050912';
    if (s.wild || random.chance(0.5)) {
        s.path(hills(s, h * 0.76, h * 0.12, 0.5), '#0c1530');
        for (let i = 0; i < 18; i++)
            fir(s, random.next() * w, h * 1.01, h * random.between(0.12, 0.34), dark);
    } else houses(s, h * 0.93, h * 0.24, dark, 0.22, true);
}

export function sunset(s: Sketch): void {
    const { random, w, h } = s;
    const base = h * random.between(0.7, 0.82);
    const air = drawSky(s, base, 9);
    for (let i = 0; i < 5; i++)
        s.ellipse(
            random.next() * w,
            base * random.between(0.45, 0.85),
            w * random.between(0.2, 0.45),
            h * random.between(0.006, 0.018),
            random.pick(['#ffcf9a', '#f08a8a', '#fbe3b8']),
            'opacity="0.5"',
        );
    if (s.wild || random.chance(0.5)) {
        s.path(hills(s, base - h * 0.06, h * 0.12, 0.5), mix(air.horizon, air.shade, 0.55));
        s.path(hills(s, base + h * 0.03, h * 0.1, 0.45), mix(air.horizon, air.shade, 0.85));
        s.path(hills(s, base + h * 0.12, h * 0.05, 0.4), air.shade);
    } else {
        houses(s, base, h * 0.2, mix(air.horizon, air.shade, 0.5), 0.1, false);
        houses(s, base + h * 0.06, h * 0.17, air.shade, 0.3, true);
        s.path(hills(s, base + h * 0.04, h * 0.05, 0.4), mix(air.shade, '#000000', 0.3));
    }
    birds(s, random.int(3, 9), air.shade, base * 0.8);
}

function burst(s: Sketch, x: number, y: number, r: number, color: string, random: Random): void {
    s.glow(x, y, r * 1.3, color, 0.4);
    const rays = random.int(18, 30);
    for (let i = 0; i < rays; i++) {
        const angle = (i / rays) * Math.PI * 2;
        const far = r * random.between(0.75, 1.05);
        const [dx, dy] = [Math.cos(angle), Math.sin(angle)];
        s.line(
            `M${n(x + dx * r * 0.2)} ${n(y + dy * r * 0.2)}Q${n(x + dx * far * 0.7)} ${n(y + dy * far * 0.7)} ${n(x + dx * far)} ${n(y + dy * far + r * 0.1)}`,
            color,
            r * 0.014,
            'opacity="0.85"',
        );
        s.circle(x + dx * far, y + dy * far + r * 0.1, r * 0.022, '#ffffff');
    }
}

export function fireworks(s: Sketch): void {
    const { random, w, h } = s;
    s.rect(
        0,
        0,
        w,
        h,
        s.linear([
            [0, '#070b20'],
            [1, '#2c2f5e'],
        ]),
    );
    stars(s, h * 0.5);
    for (let i = 0; i < 6; i++) {
        const own = random.between(0, 1);
        const grow = s.t ? Math.min(1, ((s.t * 0.45 + own) % 1) * 1.6) : 1;
        burst(
            s,
            w * random.between(0.12, 0.88),
            h * random.between(0.12, 0.5),
            Math.min(w, h) * random.between(0.1, 0.24) * grow,
            random.pick(['#ffcf6b', '#ff7f8a', '#8fd6ff', '#b8f09a', '#e2a8ff']),
            random,
        );
    }
    houses(s, h * 0.92, h * 0.2, '#0a0e22', 0.5, true);
    for (let i = 0; i < 12; i++)
        fir(s, random.next() * w, h * 1.02, h * random.between(0.08, 0.17), '#050914');
}

export function garden(s: Sketch): void {
    const { random, w, h } = s;
    const ground = h * random.between(0.5, 0.58);
    const air = drawSky(s, ground, 4);
    const dim = s.light === 'day' || s.light === 'dawn' ? 0.03 : s.light === 'grey' ? 0.14 : 0.45;
    const tint = (color: string) => mix(color, air.shade, dim);
    const winter = s.season === 'winter';
    const grass = tint(
        { winter: '#eef3f6', spring: '#8fbf66', summer: '#6da552', autumn: '#a9a052' }[s.season],
    );
    for (let i = 0; i < 9; i++)
        s.path(
            lump(random, (i / 8) * w, ground - h * 0.03, w * 0.09, h * random.between(0.06, 0.12)),
            tint(winter ? '#8a98a0' : mix('#5a8a4c', '#8a9a4a', random.next())),
        );
    s.rect(
        0,
        ground,
        w,
        h - ground,
        s.between(ground, h, [
            [0, grass],
            [1, mix(grass, '#2f4a24', winter ? 0.05 : 0.3)],
        ]),
    );
    const [x, size] = [w * random.pick([0.1, 0.55]), h * 0.27];
    const wall = tint(random.pick(['#d9b98a', '#a8c0c4', '#c98f6a', '#e3dcc6']));
    s.rect(x, ground - size * 0.55, size * 1.35, size * 0.72, wall);
    for (let i = 1; i < 7; i++)
        s.rect(
            x,
            ground - size * 0.55 + i * size * 0.1,
            size * 1.35,
            1.5,
            mix(wall, '#000000', 0.16),
        );
    s.path(
        `M${n(x - size * 0.12)} ${n(ground - size * 0.5)}L${n(x + size * 0.67)} ${n(ground - size * 1.1)}L${n(x + size * 1.47)} ${n(ground - size * 0.5)}Z`,
        winter ? '#f5f9fb' : tint('#9a4a38'),
    );
    for (const dx of [0.18, 0.86]) {
        s.rect(x + dx * size, ground - size * 0.38, size * 0.3, size * 0.3, '#fdfaf0');
        s.rect(
            x + (dx + 0.03) * size,
            ground - size * 0.35,
            size * 0.24,
            size * 0.24,
            s.light === 'day' ? '#a9cfe0' : '#ffdf9a',
        );
    }
    if (winter) {
        const wood = tint('#8a6a4e');
        for (const y of [0.05, 0.085]) s.rect(0, ground + h * y, w, h * 0.01, wood);
        for (let i = 0; i < 26; i++) {
            s.rect((i / 25) * w - 5, ground + h * 0.03, w * 0.012, h * 0.09, wood);
            s.ellipse((i / 25) * w + 2, ground + h * 0.03, w * 0.01, h * 0.006, '#ffffff');
        }
        for (let i = 0; i < 4; i++) {
            s.path(
                hills(s, h * (0.68 + i * 0.08), h * 0.05, 0.3),
                i % 2 ? '#ffffff' : tint('#dbe6ee'),
            );
            for (let k = 0; k < 7; k++) {
                const [px, py] = [random.next() * w, h * (0.74 + i * 0.08)];
                for (const lean of [-1, -0.3, 0.4, 1])
                    s.line(
                        `M${n(px)} ${n(py)}q${n(lean * 6)} ${n(-h * 0.02)} ${n(lean * 13)} ${n(-h * 0.045)}`,
                        wood,
                        2.4,
                    );
            }
        }
        for (const px of [0.05, 0.95])
            fir(s, px * w, h * 0.97, h * random.between(0.35, 0.5), tint('#2f5a4a'), true);
        return falling(s, 90, ['#ffffff'], 2.5);
    }
    if (random.chance(0.6)) {
        // A greenhouse
        const [gx, gy, g] = [x < w * 0.4 ? w * 0.66 : w * 0.1, ground + h * 0.06, h * 0.2];
        s.path(
            `M${n(gx)} ${n(gy)}V${n(gy - g * 0.55)}Q${n(gx + g * 0.75)} ${n(gy - g * 1.35)} ${n(gx + g * 1.5)} ${n(gy - g * 0.55)}V${n(gy)}Z`,
            '#dff0ee',
            'opacity="0.66" stroke="#f7fbfa" stroke-width="3"',
        );
        for (let i = 1; i < 6; i++)
            s.line(
                `M${n(gx + (i / 6) * g * 1.5)} ${n(gy)}v${n(-g * 0.8)}`,
                '#f7fbfa',
                2,
                'opacity="0.8"',
            );
        for (let i = 0; i < 8; i++)
            s.circle(
                gx + g * random.between(0.1, 1.4),
                gy - g * random.between(0.1, 0.4),
                g * 0.06,
                random.pick(['#5a9a4a', '#d8483a', '#5a9a4a']),
                'opacity="0.75"',
            );
    }
    const earth = tint('#6b4a32');
    for (let row = 0; row < 4; row++) {
        const y = h * (0.7 + row * 0.082);
        const thick = h * (0.02 + row * 0.006);
        s.rect(-5, y, w + 10, thick, earth, `rx="${n(thick / 2)}"`);
        const plant = random.pick(['bush', 'flower', 'leaf', 'berry'] as const);
        const count = 24 - row * 3;
        for (let i = 0; i < count; i++) {
            const px = ((i + random.between(0.2, 0.8)) / count) * w;
            const p = h * (0.022 + row * 0.007);
            const green = tint(random.pick(['#4f8f43', '#6aa84f', '#3f7a3f']));
            for (const lean of [-0.6, 0, 0.6])
                s.line(
                    `M${n(px)} ${n(y)}q${n(lean * p * 0.4)} ${n(-p * 0.8)} ${n(lean * p)} ${n(-p * 1.2)}`,
                    green,
                    p * 0.28,
                );
            if (plant === 'flower')
                s.circle(
                    px,
                    y - p * 1.4,
                    p * 0.36,
                    tint(random.pick(['#e2574c', '#f2c14e', '#e88ab0', '#ffffff'])),
                );
            if (plant === 'berry') s.circle(px + p * 0.4, y - p * 0.4, p * 0.24, tint('#d8322f'));
            if (plant === 'leaf') s.ellipse(px, y - p * 0.6, p * 0.8, p * 0.5, green);
        }
    }
}

export function flowers(s: Sketch): void {
    const { random, w, h } = s;
    const warm = random.pick(['#f6d9c4', '#dfe9d0', '#d9e6ef', '#f3e2ea', '#f6ebc8']);
    s.rect(
        0,
        0,
        w,
        h,
        s.linear([
            [0, mix(warm, '#ffffff', 0.45)],
            [1, mix(warm, '#5a7a4a', 0.35)],
        ]),
    );
    for (let i = 0; i < 26; i++)
        s.circle(
            random.next() * w,
            random.next() * h,
            Math.min(w, h) * random.between(0.02, 0.09),
            random.pick(['#ffffff', '#ffe9b0', '#cfe6b0', '#f7c6cf']),
            `opacity="${n(random.between(0.1, 0.35))}"`,
        );
    const colors = random.pick([
        ['#e2475a', '#f07a86', '#fbd0d0'],
        ['#f0b429', '#f7cf5a', '#fff0b8'],
        ['#8a5fc0', '#a98ad8', '#e0d0f5'],
        ['#ffffff', '#f4eef6', '#f7dfe6'],
        ['#e8743b', '#f59a5a', '#ffdcb0'],
    ]);
    const small = Math.min(w, h);
    for (let i = 0; i < 17; i++) {
        const share = i / 16;
        const size = small * (0.05 + share * 0.085) * random.between(0.85, 1.15);
        const [x, y] = [
            random.between(0.04, 0.96) * w + Math.sin(s.t * 1.3 + i) * w * 0.006,
            h * (0.74 - share * 0.28) + random.between(-0.18, 0.24) * h,
        ];
        const green = mix('#3f7a3f', warm, 0.5 - share * 0.45);
        s.line(
            `M${n(x)} ${n(y)}Q${n(x + size * 0.4)} ${n((y + h) / 2)} ${n(x + random.between(-1, 1) * size)} ${n(h + 10)}`,
            green,
            size * 0.09,
        );
        s.path(
            `M${n(x + size * 0.1)} ${n(y + size * 2)}q${n(size * 1.1)} ${n(-size * 0.9)} ${n(size * 1.3)} ${n(-size * 1.8)}q${n(-size * 1.3)} ${n(size * 0.5)} ${n(-size * 1.3)} ${n(size * 1.8)}Z`,
            green,
        );
        const petals = 8;
        const color = mix(random.pick(colors), warm, 0.35 - share * 0.35);
        for (let k = 0; k < petals; k++)
            s.ellipse(
                x,
                y - size * 0.55,
                size * 0.27,
                size * 0.52,
                mix(color, '#7a2f2f', k % 2 ? 0.1 : 0),
                `transform="rotate(${n((k / petals) * 360)} ${n(x)} ${n(y)})"`,
            );
        s.circle(x, y, size * 0.26, '#f2c14e');
        s.circle(x, y, size * 0.14, '#b5782a');
    }
}
