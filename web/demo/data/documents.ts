import type { Random } from './random.ts';

/** Small documents that really open. */
const bytes = (text: string): Uint8Array => new TextEncoder().encode(text);

/** One page with the standard font Helvetica, which every reader has. Only ASCII. */
function pdf(title: string, lines: readonly string[]): Uint8Array {
    const safe = (text: string) => text.replace(/[\\()]/g, '\\$&');
    const body = lines.map((line) => `(${safe(line)}) Tj T*`).join('\n');
    const content = `BT /F2 20 Tf 60 770 Td (${safe(title)}) Tj ET\nBT /F1 11.5 Tf 17 TL 60 735 Td\n${body}\nET\n0.75 0.35 0.25 rg 60 758 475 2 re f`;
    const font = (name: string) => `<< /Type /Font /Subtype /Type1 /BaseFont /${name} >>`;
    const objects = [
        '<< /Type /Catalog /Pages 2 0 R >>',
        '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>',
        `<< /Length ${content.length} >>\nstream\n${content}\nendstream`,
        font('Helvetica'),
        font('Helvetica-Bold'),
    ];
    let file = '%PDF-1.4\n';
    const places = objects.map((object, i) => {
        const place = file.length;
        file += `${i + 1} 0 obj\n${object}\nendobj\n`;
        return `${String(place).padStart(10, '0')} 00000 n \n`;
    });
    const table = file.length;
    file += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${places.join('')}`;
    file += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${table}\n%%EOF\n`;
    return bytes(file);
}

const TOPICS: [title: string, points: string[]][] = [
    [
        'Meeting summary',
        [
            'The new filter is ready for the test environment.',
            'Reports load in four seconds now. It was forty before.',
            'Open question: who waters the cactus during the holidays?',
            'The upload needs a clear message when the connection is slow.',
            'Next demo on Thursday at 15:00. Please bring examples.',
            'The coffee machine gets its own item on the agenda.',
        ],
    ],
    [
        'English: notes for the lesson',
        [
            'since + a point in time, for + a period of time',
            'information, advice and news have no plural',
            'I have been learning English for two years.',
            'break - broke - broken, choose - chose - chosen',
            'despite the rain (never: despite of the rain)',
            'Homework: describe your street in 120 words.',
        ],
    ],
    [
        'Packing list for the hike',
        [
            'Tent, mat, sleeping bag for 0 degrees',
            'Raincoat and four pairs of dry socks',
            'Stove, gas, pot, spoon, cup, matches in a bag',
            'First aid: plasters, bandage, sun cream',
            'Food for nine days: buckwheat, nuts, chocolate, tea',
            'A good mood, 200 g per person and day',
        ],
    ],
    [
        'Care instructions',
        [
            'Dry everything in the open air before you store it.',
            'Clean with cold water and a soft sponge only.',
            'Check seams and zips once a year.',
            'Keep away from cats with sharp claws.',
            'Questions? We are open every day from 10:00 to 20:00.',
        ],
    ],
];

export function report(random: Random): Uint8Array {
    const [title, points] = random.pick(TOPICS);
    const chosen = random.shuffle(points).slice(0, random.int(4, points.length));
    const number = `No. ${random.int(100, 999)}`;
    const lines = [number, '', ...chosen.flatMap((point, i) => [`${i + 1}.  ${point}`, ''])];
    return pdf(title, [...lines, '', 'This document belongs to made-up demo data.']);
}

export function sheet(random: Random): Uint8Array {
    const names = ['Вход', 'Оплата', 'Отчёты', 'Поиск', 'Профиль', 'Доставка', 'Уведомления'];
    const rows = random
        .shuffle(names)
        .map((name) => [name, random.int(8, 60), random.int(0, 6), random.pick(['да', 'нет'])]);
    // The mark at the beginning tells Excel that this is UTF-8.
    return bytes(
        `\uFEFF${[['Раздел', 'Проверок', 'Ошибок', 'Готово'], ...rows].map((row) => row.join(';')).join('\r\n')}\r\n`,
    );
}

const NOTES = [
    'Позвонить в мастерскую насчёт рамы',
    'Вернуть книги до пятницы',
    'Проверить сборку на маленьком экране',
    'Спросить у Полины про горелку',
    'Купить плёнку, 400',
    'Записать рецепт коржиков в граммах',
    'Найти документы на велосипед',
    'Придумать подарок родителям на годовщину',
];

export function notes(random: Random): Uint8Array {
    const lines = random.shuffle(NOTES).slice(0, random.int(4, 7));
    return bytes(`Заметки\n\n${lines.map((line) => `- ${line}`).join('\n')}\n`);
}

/** Text for Word, the smallest that it accepts. */
export function minutes(random: Random): Uint8Array {
    const xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n';
    const types = 'http://schemas.openxmlformats.org/package/2006/content-types';
    const relations = 'http://schemas.openxmlformats.org/package/2006/relationships';
    const office = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships';
    const word = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main';
    const main = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml';
    const lines = ['Черновик', ...random.shuffle(NOTES).slice(0, 5)];
    const body = lines.map((line) => `<w:p><w:r><w:t>${line}</w:t></w:r></w:p>`).join('');
    return zip([
        {
            name: '[Content_Types].xml',
            data: bytes(
                `${xml}<Types xmlns="${types}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="${main}"/></Types>`,
            ),
        },
        {
            name: '_rels/.rels',
            data: bytes(
                `${xml}<Relationships xmlns="${relations}"><Relationship Id="rId1" Type="${office}/officeDocument" Target="word/document.xml"/></Relationships>`,
            ),
        },
        {
            name: 'word/document.xml',
            data: bytes(
                `${xml}<w:document xmlns:w="${word}"><w:body>${body}</w:body></w:document>`,
            ),
        },
    ]);
}

/** A round walk in an area without a name, in the middle of an ocean. */
export function gpx(random: Random): Uint8Array {
    const [lat, lon] = [-48 - random.next(), -123 - random.next()];
    const count = 160;
    const waves = [1, 2, 3, 5].map(
        (speed) => [speed, random.next() * 6.28, random.next()] as const,
    );
    const points = Array.from({ length: count + 1 }, (_, i) => {
        const angle = (i / count) * Math.PI * 2;
        const far = waves.reduce(
            (sum, [k, shift, size]) => sum + (size / k) * Math.sin(k * angle + shift),
            2.4,
        );
        const height = 640 + far * 210;
        const place = `lat="${(lat + Math.sin(angle) * far * 0.012).toFixed(6)}" lon="${(lon + Math.cos(angle) * far * 0.018).toFixed(6)}"`;
        return `<trkpt ${place}><ele>${height.toFixed(1)}</ele></trkpt>`;
    });
    return bytes(
        `<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="demo" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Маршрут</name><trkseg>\n${points.join('\n')}\n</trkseg></trk></gpx>\n`,
    );
}

/** Files without compression, all with the date 1 January 1980. */
export function zip(files: readonly { name: string; data: Uint8Array }[]): Uint8Array {
    const parts: Buffer[] = [];
    const list: Buffer[] = [];
    let place = 0;
    for (const { name, data } of files) {
        const title = Buffer.from(name);
        const common = Buffer.alloc(26);
        common.writeUInt16LE(20, 0);
        common.writeUInt16LE(0x0800, 2); // names are UTF-8
        common.writeUInt16LE(0x21, 8);
        common.writeUInt32LE(Bun.hash.crc32(data), 10);
        common.writeUInt32LE(data.byteLength, 14);
        common.writeUInt32LE(data.byteLength, 18);
        common.writeUInt16LE(title.length, 22);
        const local = Buffer.concat([Buffer.from('PK\x03\x04'), common, title, data]);
        const end = Buffer.alloc(14);
        end.writeUInt32LE(place, 10);
        list.push(Buffer.concat([Buffer.from('PK\x01\x02\x14\x00'), common, end, title]));
        parts.push(local);
        place += local.length;
    }
    const directory = Buffer.concat(list);
    const last = Buffer.alloc(22);
    last.write('PK\x05\x06', 0, 'latin1');
    last.writeUInt16LE(files.length, 8);
    last.writeUInt16LE(files.length, 10);
    last.writeUInt32LE(directory.length, 12);
    last.writeUInt32LE(place, 16);
    return new Uint8Array(Buffer.concat([...parts, directory, last]));
}
