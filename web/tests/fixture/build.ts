import { Database } from 'bun:sqlite';
import { createHash } from 'node:crypto';
import { mkdirSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import sharp from 'sharp';

/**
 * Builds a small catalog and its files, with the schema of `src/vkbackup/catalog.py`.
 * All people, ids and texts are invented.
 */
export const OWNER = 1001;
export const ALICE = 2002;
export const BORIS = 3003;
export const TEAM = 2_000_000_001;
export const SHOP = -5005;
/** Asked to be a friend, and never wrote anything. */
export const CLARA = 4004;

const SCHEMA = `
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE conversations(peer_id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL);
CREATE TABLE messages(
    peer_id INTEGER NOT NULL, msg_id TEXT NOT NULL, sender_id INTEGER, sender_name TEXT,
    is_self INTEGER NOT NULL DEFAULT 0, ts_text TEXT, ts_iso TEXT,
    ts INTEGER NOT NULL DEFAULT 0, seq INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(peer_id, msg_id)
) WITHOUT ROWID;
CREATE INDEX idx_messages_time ON messages(peer_id, ts, seq, msg_id);
CREATE TABLE message_text(
    id INTEGER PRIMARY KEY, peer_id INTEGER NOT NULL, msg_id TEXT NOT NULL, text TEXT NOT NULL,
    UNIQUE(peer_id, msg_id)
);
CREATE VIEW message_search AS
    SELECT id, replace(replace(text, 'ё', 'е'), 'Ё', 'Е') AS text FROM message_text;
CREATE VIRTUAL TABLE message_fts USING fts5(
    text, content='message_search', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2', prefix='1 2'
);
CREATE TABLE attachments(
    att_id INTEGER PRIMARY KEY, peer_id INTEGER NOT NULL, msg_id TEXT NOT NULL,
    ord INTEGER NOT NULL, type TEXT NOT NULL, category TEXT NOT NULL, url TEXT,
    url_kind TEXT NOT NULL, UNIQUE(peer_id, msg_id, ord)
);
CREATE TABLE files(
    sha256 TEXT PRIMARY KEY, size INTEGER NOT NULL, ext TEXT NOT NULL,
    media_type TEXT NOT NULL, capture_iso TEXT
);
CREATE TABLE results(
    att_id INTEGER PRIMARY KEY REFERENCES attachments(att_id), status TEXT NOT NULL,
    sha256 TEXT, http_status INTEGER, detail TEXT NOT NULL DEFAULT '', run_id TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL
);
CREATE INDEX idx_results_status ON results(status);
CREATE TABLE stored(
    sha256 TEXT NOT NULL, backend TEXT NOT NULL, path TEXT NOT NULL, stored_at TEXT NOT NULL,
    PRIMARY KEY(sha256, backend)
);
CREATE TABLE enriched(
    backend TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, content_sha256 TEXT,
    digest TEXT, PRIMARY KEY(backend, path)
);
CREATE TABLE runs(
    run_id TEXT PRIMARY KEY, command TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
    status TEXT NOT NULL, params TEXT NOT NULL
);
CREATE TABLE entries(
    id INTEGER PRIMARY KEY, section TEXT NOT NULL, key TEXT NOT NULL, number INTEGER NOT NULL,
    position INTEGER NOT NULL, current INTEGER NOT NULL, group_id TEXT NOT NULL,
    album TEXT NOT NULL, person_id INTEGER, title TEXT NOT NULL, text TEXT,
    url TEXT NOT NULL, picture TEXT NOT NULL, ts_iso TEXT, ts INTEGER NOT NULL,
    date_text TEXT NOT NULL, extra TEXT NOT NULL, attachments TEXT NOT NULL,
    hidden INTEGER NOT NULL, UNIQUE(section, key, number)
);
CREATE INDEX idx_entries_section ON entries(section, current, position);
CREATE INDEX idx_entries_person ON entries(person_id) WHERE person_id IS NOT NULL;
CREATE TABLE coverage(name TEXT PRIMARY KEY, state TEXT NOT NULL, entries INTEGER NOT NULL);
`;

interface File {
    data: Uint8Array;
    ext: string;
    type: string;
}
type Attached =
    | { file: File; category: string; url?: string; enriched?: boolean }
    | {
          category: string;
          type?: string;
          status?: string;
          detail?: string;
          http?: number;
          url?: string;
          urlKind?: string;
      };
interface Sent {
    from: number;
    at: string;
    text?: string;
    attached?: Attached[];
}

const NAMES: Record<number, string> = {
    [OWNER]: 'Olga Owner',
    [ALICE]: 'Alice Example',
    [BORIS]: 'Борис Примеров',
    [SHOP]: 'Sample Shop',
};

export interface Fixture {
    catalog: string;
    storage: string;
    /** Hashes of some files, by a short name. */
    sha: Record<'wide' | 'tall' | 'voice' | 'video' | 'pdf' | 'html' | 'enriched', string>;
    /** Attachment ids. */
    photo: number;
    albumMessage: string;
}

export const sha256 = (data: Uint8Array) => createHash('sha256').update(data).digest('hex');

async function picture(width: number, height: number, color: string): Promise<File> {
    const data = await sharp({ create: { width, height, channels: 3, background: color } })
        .jpeg({ quality: 60 })
        .toBuffer();
    return { data: new Uint8Array(data), ext: 'jpg', type: 'image/jpeg' };
}

/** A short tone, as WAV. */
function tone(seconds: number): File {
    const rate = 8000;
    const samples = rate * seconds;
    const buffer = Buffer.alloc(44 + samples * 2);
    buffer.write('RIFF', 0);
    buffer.writeUInt32LE(36 + samples * 2, 4);
    buffer.write('WAVEfmt ', 8);
    buffer.writeUInt32LE(16, 16);
    buffer.writeUInt16LE(1, 20);
    buffer.writeUInt16LE(1, 22);
    buffer.writeUInt32LE(rate, 24);
    buffer.writeUInt32LE(rate * 2, 28);
    buffer.writeUInt16LE(2, 32);
    buffer.writeUInt16LE(16, 34);
    buffer.write('data', 36);
    buffer.writeUInt32LE(samples * 2, 40);
    for (let i = 0; i < samples; i++) {
        const swell = Math.sin((i / samples) * Math.PI * 3) ** 2;
        buffer.writeInt16LE(Math.round(Math.sin(i / 4) * swell * 12_000), 44 + i * 2);
    }
    return { data: new Uint8Array(buffer), ext: 'wav', type: 'audio/wav' };
}

export async function buildFixture(root: string): Promise<Fixture> {
    rmSync(root, { recursive: true, force: true });
    const storage = join(root, 'backup');
    mkdirSync(storage, { recursive: true });
    const catalog = join(root, 'catalog.sqlite');

    const text = (content: string) => new TextEncoder().encode(content);
    const wide = await picture(1200, 600, '#356');
    const tall = await picture(600, 1000, '#a63');
    const square = await picture(700, 700, '#575');
    const voice = tone(3);
    const video: File = { data: new Uint8Array(200_000).fill(7), ext: 'mp4', type: 'video/mp4' };
    const pdf: File = { data: text('%PDF-1.4 sample'), ext: 'pdf', type: 'application/pdf' };
    const html: File = { data: text('<script>alert(1)</script>'), ext: 'html', type: 'text/html' };
    const dated = await picture(400, 300, '#246');

    const alice: Sent[] = [];
    // A long history, so that there is something to scroll: 400 messages on 100 days.
    const words = ['Tomorrow?', 'Yes, at noon', 'Ок, договорились', 'See you there'];
    for (let i = 0; i < 400; i++) {
        const day = new Date(Date.UTC(2020, 0, 1 + Math.floor(i / 4)));
        alice.push({
            from: i % 4 < 2 ? ALICE : OWNER,
            at: `${day.toISOString().slice(0, 10)}T${10 + (i % 4)}:0${i % 10}:00`,
            text: `${words[i % 4]} (${i})`,
        });
    }
    alice.push(
        { from: ALICE, at: '2021-03-05T09:00:00', text: 'Зелёная ёлка на площади' },
        { from: OWNER, at: '2021-03-05T09:01:00', text: 'Look: https://example.com/a?b=1&c=2.' },
        {
            from: ALICE,
            at: '2021-03-05T09:02:00',
            text: '<img src=x onerror=alert(1)> [id3003|Boris] said so',
        },
        {
            from: ALICE,
            at: '2021-03-05T09:10:00',
            text: 'From the trip',
            attached: [
                { file: wide, category: 'photo', url: 'https://example.com/w.jpg?size=1200x600' },
                { file: tall, category: 'photo', url: 'https://example.com/t.jpg?size=600x1000' },
                { file: square, category: 'photo' },
            ],
        },
        { from: OWNER, at: '2021-03-05T09:12:00', attached: [{ file: voice, category: 'voice' }] },
        {
            from: ALICE,
            at: '2021-03-06T10:00:00',
            attached: [
                { file: pdf, category: 'doc' },
                { file: html, category: 'doc' },
            ],
        },
        {
            from: ALICE,
            at: '2021-03-06T10:01:00',
            attached: [
                { category: 'sticker', type: 'Sticker', status: 'placeholder' },
                {
                    category: 'photo',
                    status: 'not_found_or_denied',
                    detail: 'denied: album denied',
                    url: 'https://vk.com/photo2002_1',
                    urlKind: 'vk_photo',
                },
                {
                    category: 'video',
                    status: 'external',
                    detail: 'youtube:abcdefghijk',
                    url: 'https://vk.com/video1_1',
                    urlKind: 'vk_video',
                },
                { category: 'voice', url: 'https://example.com/secret?sig=1', urlKind: 'direct' },
            ],
        },
        {
            from: OWNER,
            at: '2021-03-07T23:30:00',
            attached: [{ file: video, category: 'video' }],
        },
        {
            from: ALICE,
            at: '2021-03-08T08:00:00',
            text: 'One more',
            attached: [{ file: dated, category: 'photo', enriched: true }],
        },
        { from: OWNER, at: '2021-03-08T08:01:00', text: 'Спасибо!' },
    );
    const chats: [number, string, string, Sent[]][] = [
        [ALICE, 'dm', 'Alice Example', alice],
        [
            TEAM,
            'group',
            'Поход в горы',
            [
                { from: ALICE, at: '2022-06-01T12:00:00', text: 'Who brings the tent?' },
                { from: BORIS, at: '2022-06-01T12:01:00', text: 'Я возьму палатку' },
                { from: BORIS, at: '2022-06-01T12:02:00', text: 'И спальники' },
                {
                    from: OWNER,
                    at: '2022-06-01T12:20:00',
                    text: 'Same photo as before',
                    attached: [{ file: wide, category: 'photo' }],
                },
                { from: BORIS, at: '2022-06-02T00:30:00', text: 'Борис Примеров left the chat' },
            ],
        ],
        [
            OWNER,
            'self',
            'Saved Messages',
            [{ from: OWNER, at: '2019-05-01T10:00:00', text: 'Note' }],
        ],
        [
            SHOP,
            'community',
            'Sample Shop',
            [{ from: SHOP, at: '2018-02-03T10:00:00', text: 'Sale' }],
        ],
        [BORIS, 'dm', 'Борис Примеров', []],
    ];

    const db = new Database(catalog, { create: true });
    db.run('PRAGMA journal_mode = DELETE');
    db.run('BEGIN');
    for (const statement of SCHEMA.split(';\n')) if (statement.trim()) db.run(statement);
    const insert = (table: string, ...values: (string | number | null)[]) =>
        db
            .query(`INSERT OR IGNORE INTO ${table} VALUES(${values.map(() => '?').join(',')})`)
            .run(...values);

    async function store(file: File, enriched = false): Promise<string> {
        const hash = sha256(file.data);
        const path = `objects/sha256/${hash.slice(0, 2)}/${hash}.${file.ext}`;
        await Bun.write(join(storage, path), file.data);
        insert('files', hash, file.data.byteLength, file.ext, file.type, null);
        insert('stored', hash, 'local:/elsewhere', path, '2024-01-01T00:00:00+00:00');
        if (enriched) {
            const copy = await sharp(file.data).jpeg({ quality: 61 }).toBuffer();
            const place = `enriched/Alice/${hash.slice(0, 8)}.jpg`;
            await Bun.write(join(storage, place), copy);
            insert('enriched', 'local:/elsewhere', place, hash, sha256(new Uint8Array(copy)), null);
        }
        return hash;
    }

    let id = 100;
    let attachment = 0;
    let photo = 0;
    let albumMessage = '';
    insert('meta', 'owner_id', String(OWNER));
    insert(
        'runs',
        'r1',
        'index',
        '2024-01-01T10:00:00+00:00',
        '2024-01-01T10:01:00+00:00',
        'ok',
        '{}',
    );
    for (const [peer, kind, title, messages] of chats) {
        insert('conversations', peer, kind, title);
        for (const message of messages) {
            const msg = String(id++);
            const iso = `${message.at}+03:00`;
            insert(
                'messages',
                peer,
                msg,
                message.from,
                NAMES[message.from]!,
                Number(message.from === OWNER),
                message.at,
                iso,
                Date.parse(iso) / 1000,
                Number(msg),
            );
            if (message.text)
                db.query('INSERT INTO message_text(peer_id, msg_id, text) VALUES(?, ?, ?)').run(
                    peer,
                    msg,
                    message.text,
                );
            for (const [ord, item] of (message.attached ?? []).entries()) {
                attachment++;
                const now = '2024-01-01T00:00:00+00:00';
                if ('file' in item) {
                    if (!photo) {
                        photo = attachment;
                        albumMessage = msg;
                    }
                    const hash = await store(item.file, item.enriched);
                    insert(
                        'attachments',
                        attachment,
                        peer,
                        msg,
                        ord,
                        'File',
                        item.category,
                        item.url ?? null,
                        'direct',
                    );
                    insert('results', attachment, 'verified', hash, 200, '', 'r1', 1, now);
                } else {
                    insert(
                        'attachments',
                        attachment,
                        peer,
                        msg,
                        ord,
                        item.type ?? 'File',
                        item.category,
                        item.url ?? null,
                        item.urlKind ?? 'none',
                    );
                    if (item.status)
                        insert(
                            'results',
                            attachment,
                            item.status,
                            null,
                            item.http ?? null,
                            item.detail ?? '',
                            'r1',
                            1,
                            now,
                        );
                }
            }
        }
    }
    const entry = (
        section: string,
        person: number | null,
        title: string,
        at: string | null,
        more: {
            text?: string | null;
            url?: string;
            current?: number;
            hidden?: number;
            group?: string;
            album?: string;
            extra?: string;
            attachments?: [string, string][];
            picture?: string;
            /** Hash of the stored picture. */
            stored?: string;
        } = {},
    ) => {
        const iso = at && `${at}+03:00`;
        const position = db.query('SELECT COUNT(*) AS n FROM entries').get() as { n: number };
        insert(
            'entries',
            null,
            section,
            `${section}-${position.n}`,
            0,
            position.n,
            more.current ?? 1,
            more.group ?? '',
            more.album ?? '',
            person,
            title,
            more.text === undefined ? '' : more.text,
            more.url ?? '',
            more.picture ?? '',
            iso,
            iso ? Date.parse(iso) / 1000 : 0,
            at ?? '',
            more.extra ?? '',
            JSON.stringify(more.attachments ?? []),
            more.hidden ?? 0,
        );
        if (!more.stored) return;
        const { id } = db.query('SELECT MAX(id) AS id FROM entries').get() as { id: number };
        insert('results', -id, 'verified', more.stored, 200, '', 'r1', 1, '2024-01-01T00:00:00Z');
    };
    entry('friends', ALICE, 'Alice Example', '2017-08-09T10:00:00');
    entry('friends', BORIS, 'Борис Примеров', '2016-01-02T10:00:00', { current: 0 });
    entry('requests', CLARA, 'Clara Quiet', null);
    entry('subscriptions', SHOP, 'Sample Shop', null);
    entry('gifts', ALICE, 'Alice Before', '2018-01-01T00:30:00', { text: 'Happy <b>birthday</b>' });
    entry('gifts', ALICE, 'Alice Example', '2020-01-01T10:00:00', {
        picture: 'https://vk.ru/images/gift/7/256.png',
        stored: await store(square),
    });
    entry('friends', 6006, 'Hidden', null, { hidden: 1 });
    entry('gifts', BORIS, 'Борис Примеров', '2019-01-01T10:00:00', { text: null });
    entry('gifts', null, 'DELETED', '2015-01-01T10:00:00', {
        picture: 'https://vk.ru/images/gift/8/256.png',
    });
    entry('gifts', OWNER, 'Olga Owner', '2014-01-01T10:00:00', { text: 'To myself' });
    entry('photos', null, 'At the lake', '2019-07-01T10:00:00', {
        group: '1',
        album: 'Summer trip',
        picture: 'https://sun9-1.userapi.com/lake.jpg',
        stored: await store(square),
    });
    entry('photos', null, 'A long story about this picture. '.repeat(20).trim(), null, {
        group: '1',
        album: 'Summer trip',
        picture: 'https://sun9-1.userapi.com/story.jpg',
        stored: await store(square),
    });
    // Fits into three lines of a tile as wide as a phone, but not of the others
    entry(
        'photos',
        null,
        'A hundred letters, about the long way from the station to the old mill and back again before the rain',
        null,
        {
            group: '1',
            album: 'Summer trip',
            url: 'https://vk.com/photo1_900',
            picture: 'https://sun9-1.userapi.com/mill.jpg',
            stored: await store(square),
        },
    );
    entry('photos', null, 'With a poem', null, {
        group: '1',
        album: 'Summer trip',
        text: Array.from({ length: 40 }, (_, i) => `Line ${i + 1}`).join('\n'),
        picture: 'https://sun9-1.userapi.com/poem.jpg',
        stored: await store(square),
    });
    entry('photos', null, 'Not here yet', '2019-08-01T10:00:00', {
        group: '2',
        album: 'Waiting',
        picture: 'https://sun9-1.userapi.com/waiting.jpg',
    });
    entry('profile', null, 'City', null, { text: 'Minsk' });
    entry('profile', null, 'Mobile', null, { hidden: 1 });
    entry('names', null, '', '2013-01-01T10:00:00', { text: 'Olga Old to Olga Owner' });
    for (let i = 0; i < 130; i++)
        entry('likes', null, '', null, {
            group: i < 100 ? 'photo' : 'post',
            url: `https://vk.com/photo1_${i}`,
        });
    entry('bookmarks', null, 'Odd link', null, { group: 'link', url: 'javascript:alert(1)' });
    entry('comments', null, '', '2019-05-05T23:30:00', {
        text: 'Ещё <i>один</i> комментарий',
        url: 'https://vk.com/wall1_2',
        attachments: [
            ['Photo', 'https://vk.com/photo5_6'],
            ['Bad', 'javascript:alert(2)'],
        ],
    });
    entry('comments', null, '', '2018-05-05T10:00:00', { text: 'Gone', current: 0 });
    entry('stories', null, '', '2017-05-05T10:00:00', {
        url: 'https://vk.com/story1_1',
        current: 0,
    });
    entry('music', null, 'Artist - Song', null, { group: '1', album: 'Summer', extra: '3:15' });
    insert('coverage', 'profile/gifts.html', 'read', 5);
    insert('coverage', 'payments/cards-info.html', 'skipped', 0);
    insert('coverage', 'profile/new-thing.html', 'unknown', 2);
    db.run("INSERT INTO message_fts(message_fts) VALUES('rebuild')");
    db.run('PRAGMA user_version = 3');
    db.run('COMMIT');
    db.close();
    mkdirSync(dirname(catalog), { recursive: true });
    return {
        catalog,
        storage,
        photo,
        albumMessage,
        sha: {
            wide: sha256(wide.data),
            tall: sha256(tall.data),
            voice: sha256(voice.data),
            video: sha256(video.data),
            pdf: sha256(pdf.data),
            html: sha256(html.data),
            enriched: sha256(dated.data),
        },
    };
}
