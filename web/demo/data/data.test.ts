import { Database } from 'bun:sqlite';
import { afterAll, beforeAll, describe, expect, setDefaultTimeout, test } from 'bun:test';
import { mkdtempSync, readdirSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, relative } from 'node:path';
import { CATEGORIES, CHAT_KINDS, SECTIONS, STATUSES } from '../../src/lib/types/api.ts';
import { buildDemo, type Summary } from './build.ts';
import { startOf } from './calendar.ts';
import { CHATS } from './chats.ts';
import { PEOPLE } from './people.ts';
import { LONG } from './script.ts';
import { sha256 } from './writer.ts';

setDefaultTimeout(240_000);

const root = mkdtempSync(join(tmpdir(), 'vk-demo-test-'));
let demo: Summary;
let seconds = 0;
let db: Database;

const all = <T>(sql: string) => db.query<T, []>(sql).all();
const count = (sql: string) => db.query<{ n: number }, []>(`SELECT COUNT(*) AS n ${sql}`).get()!.n;

/** Paths of all files with their hashes. */
async function hashes(folder: string): Promise<Map<string, string>> {
    const found = new Map<string, string>();
    for (const file of readdirSync(folder, { recursive: true, withFileTypes: true })) {
        if (!file.isFile()) continue;
        const path = join(file.parentPath, file.name);
        found.set(relative(folder, path), sha256(await Bun.file(path).bytes()));
    }
    return new Map([...found].sort(([a], [b]) => (a < b ? -1 : 1)));
}

beforeAll(async () => {
    const started = performance.now();
    demo = await buildDemo(join(root, 'first'));
    seconds = (performance.now() - started) / 1000;
    db = new Database(demo.catalog, { readonly: true });
});
afterAll(() => {
    db?.close();
    rmSync(root, { recursive: true, force: true });
});

describe('building', () => {
    test('two complete builds give the same bytes', async () => {
        // Really everything twice, also pictures, videos and voices. The names of the files are
        // their hashes, but the test reads them again, and the catalog is compared as a file.
        await buildDemo(join(root, 'second'));
        const [first, second] = [
            await hashes(join(root, 'first')),
            await hashes(join(root, 'second')),
        ];
        expect([...second]).toEqual([...first]);
        rmSync(join(root, 'second'), { recursive: true });
    });

    test('is fast enough', () => expect(seconds).toBeLessThan(90));

    test('writes a catalog that the app can open', () => {
        expect(all('PRAGMA user_version')).toEqual([{ user_version: 3 }]);
        expect(all('PRAGMA journal_mode')).toEqual([{ journal_mode: 'delete' }]);
        expect(all('PRAGMA integrity_check')).toEqual([{ integrity_check: 'ok' }]);
        expect(readdirSync(join(root, 'first')).sort()).toEqual(['backup', 'catalog.sqlite']);
    });
});

describe('amounts', () => {
    test('messages and chats', () => {
        expect(demo.messages).toBe(count('FROM messages'));
        expect(demo.messages).toBeGreaterThanOrEqual(15_000);
        expect(demo.messages).toBeLessThanOrEqual(20_000);
        const kinds = all<{ kind: string; n: number }>(
            'SELECT kind, COUNT(*) AS n FROM conversations GROUP BY kind ORDER BY kind',
        );
        expect(kinds).toEqual([
            { kind: 'community', n: 3 },
            { kind: 'dm', n: 15 }, // with the empty one
            { kind: 'group', n: 6 },
            { kind: 'self', n: 1 },
        ]);
        expect(
            count('FROM conversations WHERE peer_id NOT IN (SELECT peer_id FROM messages)'),
        ).toBe(1);
        expect(PEOPLE.length).toBeGreaterThanOrEqual(55);
    });

    test('files', () => {
        const { jpg, mp4, mp3, ...others } = demo.files;
        expect(jpg).toBeGreaterThanOrEqual(450);
        expect(jpg).toBeLessThanOrEqual(700);
        expect(mp4).toBeGreaterThanOrEqual(12);
        expect(mp4).toBeLessThanOrEqual(20);
        expect(mp3).toBeGreaterThanOrEqual(60);
        expect(mp3).toBeLessThanOrEqual(100);
        const documents = Object.entries(others).filter(([ext]) => ext !== 'png');
        expect(documents.map(([ext]) => ext).sort()).toEqual([
            'csv',
            'docx',
            'gpx',
            'pdf',
            'txt',
            'zip',
        ]);
        const number = documents.reduce((sum, [, n]) => sum + n, 0);
        expect(number).toBeGreaterThanOrEqual(15);
        expect(number).toBeLessThanOrEqual(25);
        expect(demo.bytes).toBeGreaterThan(40_000_000);
        expect(demo.bytes).toBeLessThan(80_000_000);
        expect(count("FROM files WHERE ext = 'mp4' AND size > 400000")).toBe(0);
    });

    test('most attachments with a link are stored', () => {
        // With wall posts, which the page about the backup also counts as missing.
        const linked = count("FROM attachments WHERE url_kind <> 'none'");
        const stored = count("FROM results WHERE status = 'verified' AND att_id > 0");
        expect(stored / linked).toBeGreaterThan(0.92);
        expect(stored / linked).toBeLessThan(0.95);
    });

    test('every section of the archive, some of it removed later', () => {
        const sections = all<{ section: string }>('SELECT DISTINCT section FROM entries');
        expect(sections.map(({ section }) => section).sort()).toEqual([...SECTIONS].sort());
        expect(count('FROM entries WHERE current = 0')).toBeGreaterThan(5);
        expect(count("FROM entries WHERE hidden = 1 AND section = 'profile'")).toBeGreaterThan(1);
        const states = all<{ state: string }>('SELECT DISTINCT state FROM coverage ORDER BY state');
        expect(states.map(({ state }) => state)).toEqual([
            'empty',
            'index',
            'read',
            'skipped',
            'unknown',
        ]);
    });
});

describe('dates', () => {
    test('messages are from two years', () => {
        const [range] = all<{ low: number; high: number }>(
            'SELECT MIN(ts) AS low, MAX(ts) AS high FROM messages',
        );
        expect(range!.low).toBeGreaterThanOrEqual(startOf('2024-12-01'));
        expect(range!.high).toBeLessThan(startOf('2026-12-01'));
        const months = count('FROM (SELECT DISTINCT substr(ts_iso, 1, 7) FROM messages)');
        expect(months).toBe(24);
    });

    test('all forms of a date say the same', () => {
        const wrong = `FROM messages WHERE ts <> CAST(strftime('%s', ts_iso) AS INTEGER)
            OR ts_iso NOT LIKE '%+03:00' OR ts_text NOT LIKE '%m on %'`;
        expect(count(wrong)).toBe(0);
        const entries =
            "FROM entries WHERE ts <> COALESCE(CAST(strftime('%s', ts_iso) AS INTEGER), 0)";
        expect(count(entries)).toBe(0);
    });

    test('numbers of messages follow the time', () => {
        const wrong = `FROM (SELECT seq, LAG(seq) OVER (ORDER BY ts, seq) AS before FROM messages)
            WHERE seq < before`;
        expect(count(wrong)).toBe(0);
        expect(count('FROM messages WHERE CAST(seq AS TEXT) <> msg_id')).toBe(0);
    });

    test('nights are quiet', () => {
        const night = count("FROM messages WHERE substr(ts_iso, 12, 2) BETWEEN '02' AND '06'");
        expect(night / demo.messages).toBeLessThan(0.01);
    });
});

describe('links between tables', () => {
    test.each([
        ['messages', 'peer_id NOT IN (SELECT peer_id FROM conversations)'],
        ['message_text', '(peer_id, msg_id) NOT IN (SELECT peer_id, msg_id FROM messages)'],
        ['attachments', '(peer_id, msg_id) NOT IN (SELECT peer_id, msg_id FROM messages)'],
        ['results', 'att_id > 0 AND att_id NOT IN (SELECT att_id FROM attachments)'],
        ['results', "att_id < 0 AND -att_id NOT IN (SELECT id FROM entries WHERE picture <> '')"],
        ['results', 'run_id NOT IN (SELECT run_id FROM runs)'],
        ['results', 'sha256 IS NOT NULL AND sha256 NOT IN (SELECT sha256 FROM stored)'],
        ['results', "(status = 'verified') <> (sha256 IS NOT NULL)"],
        ['stored', 'sha256 NOT IN (SELECT sha256 FROM files)'],
        ['files', 'sha256 NOT IN (SELECT sha256 FROM results WHERE sha256 IS NOT NULL)'],
        ['attachments', "(url IS NULL) <> (url_kind = 'none')"],
    ])('no loose rows in %s where %s', (table, where) =>
        expect(count(`FROM ${table} WHERE ${where}`)).toBe(0),
    );

    test('a message has a text or an attachment', () => {
        const empty = `FROM messages WHERE (peer_id, msg_id) NOT IN
            (SELECT peer_id, msg_id FROM message_text UNION SELECT peer_id, msg_id FROM attachments)`;
        expect(count(empty)).toBe(0);
    });

    test('only words that the app knows', () => {
        const known = (sql: string, words: readonly string[]) =>
            expect(all<{ word: string }>(sql).filter(({ word }) => !words.includes(word))).toEqual(
                [],
            );
        known('SELECT DISTINCT kind AS word FROM conversations', CHAT_KINDS);
        known('SELECT DISTINCT category AS word FROM attachments', CATEGORIES);
        known('SELECT DISTINCT status AS word FROM results', STATUSES);
    });

    test('files are where the catalog says', async () => {
        const files = await hashes(demo.storage);
        const rows = all<{ sha256: string; size: number; path: string }>(
            'SELECT s.sha256, size, path FROM stored s JOIN files f ON f.sha256 = s.sha256',
        );
        expect(files.size).toBe(rows.length);
        for (const { sha256: hash, size, path } of rows) {
            expect(files.get(path)).toBe(hash);
            expect(statSync(join(demo.storage, path)).size).toBe(size);
        }
    });
});

describe('texts', () => {
    /** Everything that somebody can read. */
    const visible = () => [
        ...all<{ text: string }>('SELECT text FROM message_text'),
        ...all<{ text: string }>('SELECT title AS text FROM conversations'),
        ...all<{ text: string }>(
            'SELECT title || char(10) || text || char(10) || album || char(10) || extra AS text FROM entries',
        ),
    ];

    test('search finds Russian and English words', () => {
        const writable = Database.deserialize(db.serialize());
        // Fails if the index and the texts differ.
        writable.run("INSERT INTO message_fts(message_fts) VALUES('integrity-check')");
        writable.close();
        const found = (word: string) =>
            count(`FROM message_fts WHERE message_fts MATCH '"${word}"'`);
        expect(found('кошка')).toBeGreaterThan(20);
        expect(found('good')).toBeGreaterThan(20);
        // Written with ё, and in the index with е
        expect(found('елка')).toBeGreaterThan(0);
        expect(found('ёлка')).toBe(0);
    });

    test('long sentences seldom repeat', () => {
        const texts = all<{ text: string }>('SELECT text FROM message_text')
            .map(({ text }) => text)
            .filter((text) => text.length > LONG);
        const different = new Set(texts).size;
        expect(different).toBeGreaterThan(1500);
        expect(different / texts.length).toBeGreaterThanOrEqual(0.6);
        // Nor within a single chat much more often than that
        for (const { key, id } of CHATS) {
            const [row] = all<{ n: number; most: number }>(
                `SELECT COUNT(*) AS n, COUNT(DISTINCT text) AS most FROM message_text
                 WHERE peer_id = ${id} AND length(text) > ${LONG}`,
            );
            if (row!.n) expect([key, row!.most / row!.n > 0.5]).toEqual([key, true]);
        }
    });

    test('nothing is left to fill in', () => {
        const odd = visible().filter(({ text }) =>
            /[{}⟦⟧⏎<>]|undefined|NaN|\[object|null|@(?:photo|doc|voice|sticker)|\[(?!id\d+\|)/.test(
                // A joke in the chat of the team has a customer called Null.
                text.replace(/\bNull\b/g, ''),
            ),
        );
        expect(odd).toEqual([]);
        expect(visible().filter(({ text }) => / {2}| [,.!?](?:\s|$)/.test(text))).toEqual([]);
    });

    test('links lead only to example.com, or to pages of VK that cannot exist', () => {
        const urls = [
            ...all<{ url: string }>('SELECT url FROM attachments WHERE url IS NOT NULL'),
            ...all<{ url: string }>("SELECT url FROM entries WHERE url <> ''"),
            ...all<{ url: string }>("SELECT picture AS url FROM entries WHERE picture <> ''"),
            ...all<{ attachments: string }>('SELECT attachments FROM entries').flatMap(
                ({ attachments }) =>
                    (JSON.parse(attachments) as [string, string][]).map(([, url]) => ({ url })),
            ),
            ...visible().flatMap(({ text }) =>
                [...text.matchAll(/https?:\/\/\S+/g)].map(([url]) => ({ url })),
            ),
        ].map(({ url }) => new URL(url));
        expect(new Set(urls.map(({ hostname }) => hostname))).toEqual(
            new Set(['example.com', 'vk.com']),
        );
        const real = urls.filter(
            ({ hostname, pathname }) =>
                hostname === 'vk.com' && !/^\/[a-z]+-?900[0-3]\d{8}(?:_\d+)?$/.test(pathname),
        );
        expect(real.map(String)).toEqual([]);
    });
});
