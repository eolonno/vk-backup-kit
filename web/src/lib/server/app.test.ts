import { afterAll, beforeAll, describe, expect, test } from 'bun:test';
import { copyFileSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { Database } from 'bun:sqlite';
import {
    ALICE,
    BORIS,
    buildFixture,
    OWNER,
    TEAM,
    type Fixture,
    CLARA,
    SHOP,
} from '../../../tests/fixture/build.ts';
import { createApp, type App } from './app.ts';
import { parseConfig } from './config/index.ts';
import { Catalog, openCatalog, SCHEMA_VERSION } from './db/catalog.ts';
import { loadFeature } from './features.ts';
import { SnapshotRepository } from './repositories/snapshot.ts';
import { MediaService } from './services/media.ts';
import type { CoverageData } from '../features/coverage/server.ts';
import type { ChatOverviewData } from '../features/chat-overview/server.ts';
import type { OverviewData } from '../features/overview/server.ts';

const root = mkdtempSync(join(tmpdir(), 'vkweb-'));
let fixture: Fixture;
let app: App;

beforeAll(async () => {
    fixture = await buildFixture(join(root, 'data'));
    app = await createApp(
        parseConfig({
            VKBACKUP_CATALOG: fixture.catalog,
            VKBACKUP_LOCAL_ROOT: fixture.storage,
            VKBACKUP_CACHE_DIR: join(root, 'cache'),
            LOG_LEVEL: 'silent',
        }),
    );
});
afterAll(() => {
    app.catalog.close();
    rmSync(root, { recursive: true, force: true });
});

describe('catalog', () => {
    test('knows the schema version of the Python side', async () => {
        const source = await Bun.file(
            join(import.meta.dir, '../../../../src/vkbackup/catalog.py'),
        ).text();
        expect(source).toContain(`\nSCHEMA_VERSION = ${SCHEMA_VERSION}\n`);
    });

    test('cannot be written to', () => {
        expect(() => app.catalog.db.run('DELETE FROM meta')).toThrow(/readonly|read-only/);
    });

    test('explains what is wrong with a file', () => {
        expect(() => openCatalog(join(root, 'missing.sqlite'))).toThrow('no catalog at');
        const path = join(root, 'other.sqlite');
        const db = new Database(path, { create: true });
        db.run('CREATE TABLE x(y)');
        expect(() => openCatalog(path)).toThrow('is not a vkbackup catalog');
        db.run('PRAGMA user_version = 1');
        expect(() => openCatalog(path)).toThrow('run `vkbackup index` once');
        db.run('PRAGMA user_version = 99');
        expect(() => openCatalog(path)).toThrow('update the viewer');
        db.close();
    });
});

test('people without an id are counted by their names', async () => {
    const path = join(root, 'nameless.sqlite');
    copyFileSync(fixture.catalog, path);
    const db = new Database(path);
    const add = db.query(
        `INSERT INTO messages(peer_id, msg_id, sender_id, sender_name, is_self, seq, ts, ts_text)
         VALUES(?, ?, NULL, ?, ?, 0, ?, '')`,
    );
    const senders = [
        ['Anna', 0],
        ['Anna', 0],
        ['Boris', 0],
        [null, 0],
        ['Me', 1],
        ['Old', 1],
    ];
    senders.forEach(([name, own], i) => add.run(TEAM, `n${i}`, name!, own!, 1_700_000_000 + i));
    db.close();
    const catalog = new Catalog(path);
    const chat = (await new SnapshotRepository(catalog, app.clock).get()).byId.get(TEAM)!;
    catalog.close();
    const nameless = [...chat.senders.values()].filter((sender) => sender.id === null);
    expect(nameless.map(({ name, own, messages }) => [name, own, messages])).toEqual([
        ['Anna', false, 2],
        ['Boris', false, 1],
        ['', false, 1],
        ['Old', true, 2],
    ]);
    expect(nameless[0]!.lastTs - nameless[0]!.firstTs).toBe(1);
});

describe('chats', () => {
    test('lists the most recent first, with a preview', async () => {
        const chats = await app.chats.list();
        expect(chats.map((chat) => chat.kind)).toEqual(['group', 'dm', 'self', 'community', 'dm']);
        const [team, alice] = chats;
        expect(team).toMatchObject({ messages: 5, media: 1, lastDate: '2022-06-02' });
        expect(team!.preview).toMatchObject({ notice: true, text: 'Борис Примеров left the chat' });
        expect(alice!.preview).toEqual({
            text: 'Спасибо!',
            own: true,
            notice: false,
            sender: null,
            category: null,
        });
        expect(chats.at(-1)).toMatchObject({ messages: 0, preview: null, lastDate: null });
    });

    test('rejects an unknown chat', async () => {
        await expect(app.chats.get(42)).rejects.toThrow('no such chat');
    });
});

describe('messages', () => {
    test('pages through a whole chat in both directions', () => {
        const all: string[] = [];
        let page = app.messages.page(ALICE, 60, { at: 'end' });
        expect(page.newer).toBe(false);
        all.unshift(...page.messages.map((m) => m.id));
        while (page.older) {
            page = app.messages.page(ALICE, 60, { at: 'before', id: page.messages[0]!.id });
            all.unshift(...page.messages.map((m) => m.id));
        }
        expect(all).toHaveLength(410);
        expect(new Set(all).size).toBe(410);

        const forward = [all[0]!];
        do {
            page = app.messages.page(ALICE, 60, { at: 'after', id: forward.at(-1)! });
            forward.push(...page.messages.map((m) => m.id));
        } while (page.newer);
        expect(forward).toEqual(all);
    });

    test('opens around a message', () => {
        const page = app.messages.page(ALICE, 20, { at: 'around', id: fixture.albumMessage });
        expect(page.target).toBe(fixture.albumMessage);
        expect(page.messages.findIndex((m) => m.id === page.target)).toBe(10);
        expect(page).toMatchObject({ older: true, newer: false });
        expect(() => app.messages.page(TEAM, 20, { at: 'around', id: 'nope' })).toThrow(
            'no such message',
        );
    });

    test('a page of one is the message itself', () => {
        const id = fixture.albumMessage;
        const page = app.messages.page(ALICE, 1, { at: 'around', id });
        expect(page.messages.map((m) => m.id)).toEqual([id]);
        const media = app.mediaList.page(ALICE, 1, ['photo'], { at: 'around', id: fixture.photo });
        expect(media.items.map((i) => i.id)).toEqual([fixture.photo]);
    });

    test('opens at a date, or at the closest message after it', () => {
        const at = (date: string) => {
            const page = app.messages.page(ALICE, 20, { at: 'date', date });
            return page.messages.find((m) => m.id === page.target);
        };
        expect(at('2020-02-01')).toMatchObject({ date: '2020-02-01', time: '10:04' });
        expect(at('2020-12-24')).toMatchObject({ date: '2021-03-05', time: '09:00' });
        expect(at('2010-01-01')?.date).toBe('2020-01-01');
        expect(at('2030-01-01')?.text).toBe('Спасибо!');
    });

    test('describes attachments, and never gives away signed links', () => {
        const { messages } = app.messages.page(ALICE, 20, { at: 'end' });
        const album = messages.find((m) => m.id === fixture.albumMessage)!;
        expect(album.attachments.map((a) => [a.file?.width, a.file?.height])).toEqual([
            [1200, 600],
            [600, 1000],
            [null, null],
        ]);
        expect(album.attachments[0]).toMatchObject({ link: null, reason: null });
        const missing = messages.flatMap((m) => m.attachments).filter((a) => !a.file);
        expect(missing.map((a) => [a.reason, a.link])).toEqual([
            ['not_in_export', null],
            ['private_album', 'https://vk.com/photo2002_1'],
            ['external', 'https://www.youtube.com/watch?v=abcdefghijk'],
            ['pending', null],
        ]);
        expect(JSON.stringify(messages)).not.toContain('sig=1');
    });
});

describe('media list', () => {
    test('pages in both directions and around a picture', () => {
        const kinds = ['photo', 'video'] as const;
        const first = app.mediaList.page(ALICE, 2, kinds, { at: 'newest' });
        expect(first.items.map((i) => i.file.kind)).toEqual(['photo', 'video']);
        expect(first).toMatchObject({ newer: false, older: true });
        const second = app.mediaList.page(ALICE, 5, kinds, {
            at: 'before',
            id: first.items[1]!.id,
        });
        expect(second.items).toHaveLength(3);
        expect(second.older).toBe(false);
        const back = app.mediaList.page(ALICE, 5, kinds, { at: 'after', id: second.items[0]!.id });
        expect(back.items.map((i) => i.id)).toEqual(first.items.map((i) => i.id));
        const around = app.mediaList.page(ALICE, 4, kinds, { at: 'around', id: fixture.photo });
        expect(around.items.map((i) => i.id)).toContain(fixture.photo);
        expect(around.newer).toBe(true);
    });

    test('filters by kind', () => {
        const page = app.mediaList.page(ALICE, 10, ['other'], { at: 'newest' });
        expect(page.items.map((i) => i.file.ext)).toEqual(['html', 'pdf']);
        expect(app.mediaList.page(ALICE, 10, ['audio'], { at: 'newest' }).items).toHaveLength(1);
    });
});

describe('search', () => {
    const find = (text: string, more = {}) => app.search.search({ text, ...more }, 30, null);

    test('finds beginnings of words, and е for ё', async () => {
        for (const text of ['зелен', 'ЗЕЛЁНАЯ елка', '"ёлка на площади"']) {
            const { hits } = await find(text);
            expect(hits.map((hit) => hit.message.date)).toEqual(['2021-03-05']);
        }
        const { hits } = await find('елка');
        expect(hits[0]!.snippet.filter((part) => part.match).map((part) => part.text)).toEqual([
            'ёлка',
        ]);
        expect((await find('"на ёлка"')).total).toBe(0);
    });

    test('survives any input', async () => {
        for (const text of ['', '"a\0b"', '"', '""', '* OR (', 'a:b^', "'", '-', '_', '"-"'])
            expect((await find(text)).total).toBeGreaterThanOrEqual(0);
    });

    test('filters by chat, sender and local date', async () => {
        expect((await find('палатку')).total).toBe(1);
        expect((await find('палатку', { chat: ALICE })).total).toBe(0);
        expect((await find('палатку', { sender: BORIS })).total).toBe(1);
        expect((await find('палатку', { sender: 'me' })).total).toBe(0);
        expect((await find('left', { from: '2022-06-02', to: '2022-06-02' })).total).toBe(1);
        expect((await find('left', { to: '2022-06-01' })).total).toBe(0);
    });

    test('matches the catalog that is there now', async () => {
        const path = join(root, 'swap.sqlite');
        copyFileSync(fixture.catalog, path);
        const other = await createApp({ ...app.config, catalog: path });
        const tents = () => other.search.search({ text: 'палатку', chat: TEAM }, 30, null);
        expect(tents().total).toBe(1);
        await other.snapshots.get();

        // The same messages with other ids, as after building the catalog again. Writing into
        // the file keeps its inode, which a new file can get as well.
        const next = join(root, 'next.sqlite');
        copyFileSync(fixture.catalog, next);
        const db = new Database(next);
        const max = db.query<{ n: number }, []>('SELECT MAX(id) AS n FROM message_text').get()!.n;
        db.run('UPDATE message_text SET id = -id');
        db.run('UPDATE message_text SET id = ? + 1 + id', [max]);
        db.run("INSERT INTO message_fts(message_fts) VALUES('rebuild')");
        db.run(
            `UPDATE messages SET ts = 0 WHERE peer_id = ? AND msg_id IN
             (SELECT msg_id FROM message_text WHERE text LIKE '%палатку%')`,
            [TEAM],
        );
        db.run('PRAGMA journal_mode = DELETE');
        db.close();
        writeFileSync(path, readFileSync(next));
        const { hits, total, chats } = tents();
        expect(total).toBe(1);
        expect(hits[0]!.chat.id).toBe(TEAM);
        expect(chats.map((chat) => [chat.id, chat.count])).toEqual([[TEAM, 1]]);

        // It has no date any more, so it is neither before nor after one.
        const until = other.search.search({ text: 'палатку', to: '2030-01-01' }, 30, null);
        expect(until.total).toBe(0);
        other.catalog.close();
    });

    test('and the chat list work again after the catalog was missing', async () => {
        const path = join(root, 'missing-for-a-while.sqlite');
        const catalog = new Catalog(path);
        const snapshots = new SnapshotRepository(catalog, app.clock);
        await expect(snapshots.get()).rejects.toThrow('no catalog');
        copyFileSync(fixture.catalog, path);
        expect((await snapshots.get()).chats).toHaveLength(5);
        catalog.close();
    });

    test('pages without gaps, newest first', async () => {
        const seen: string[] = [];
        let cursor: string | null = null;
        do {
            const page = await app.search.search({ text: 'noon' }, 30, cursor);
            expect(page.total).toBe(100);
            seen.push(...page.hits.map((hit) => hit.message.id));
            cursor = page.next;
        } while (cursor);
        expect(new Set(seen).size).toBe(100);
        expect(seen).toEqual(seen.toSorted((a, b) => Number(b) - Number(a)));
        expect(() => app.search.search({ text: 'noon' }, 30, '1')).toThrow('cursor');
    });
});

describe('statistics', () => {
    test('overview adds up', async () => {
        const { data } = await loadFeature(app, 'archive', undefined);
        const overview = data as OverviewData;
        const { chats, messages, media, files, people } = overview;
        // The same picture was sent to two chats.
        expect([chats, messages, media, files, people]).toEqual([5, 417, 9, 8, 2]);
        expect(overview.activity!.all.reduce((a, b) => a + b)).toBe(417);
        expect(overview.rhythm.counts.reduce((a, b) => a + b)).toBe(417);
        expect(overview.topByMessages[0]).toMatchObject({ id: ALICE, messages: 410 });
    });

    test('coverage separates what is missing from what was never there', async () => {
        const { data } = await loadFeature(app, 'archive', 'coverage');
        const coverage = data as CoverageData;
        expect(coverage).toMatchObject({ total: 13, stored: 9, notInExport: 1, missing: 3 });
        expect(coverage.reasons.map((r) => r.reason).sort()).toEqual([
            'external',
            'pending',
            'private_album',
        ]);
    });

    test('a chat has participants and days in the configured time zone', async () => {
        const { data } = await loadFeature(app, 'chat', undefined, TEAM);
        const stats = data as ChatOverviewData;
        expect(stats.participants.map((p) => [p.id, p.messages])).toEqual([
            [BORIS, 3],
            [ALICE, 1],
            [OWNER, 1],
        ]);
        expect(stats).toMatchObject({ activeDays: 2, longestStreak: 2, lastDate: '2022-06-02' });
        await expect(loadFeature(app, 'chat', 'coverage', TEAM)).rejects.toThrow('no such');
    });
});

describe('people', () => {
    const names = async (filter: Parameters<App['people']['list']>[0]) =>
        (await app.people.list(filter)).people.map((person) => person.name);

    test('lists everyone the archive knows, the most active first', async () => {
        const { people, total } = await app.people.list({});
        expect(people.map((p) => [p.id, p.messages, p.friend])).toEqual([
            [ALICE, 207, true],
            [BORIS, 3, false],
            [SHOP, 1, false],
            [CLARA, 0, false],
        ]);
        expect(total).toBe(4);
        expect(people[0]).toMatchObject({ name: 'Alice Example', lastDate: '2022-06-01' });
        expect(people[3]).toMatchObject({ name: 'Clara Quiet', lastDate: null });
    });

    test('can be searched and filtered', async () => {
        expect(await names({ text: 'примеров бор' })).toEqual(['Борис Примеров']);
        expect(await names({ text: 'alice before' })).toEqual(['Alice Example']); // an old name
        expect(await names({ kind: 'friends' })).toEqual(['Alice Example']);
        expect(await names({ kind: 'communities' })).toEqual(['Sample Shop']);
        expect(await names({ text: 'nobody' })).toEqual([]);
    });

    test('comes in pages', async () => {
        const { people, total, pages } = await app.people.list({ page: 2, size: 3 });
        expect([people.map((p) => p.id), total, pages]).toEqual([[CLARA], 4, 2]);
        expect(await app.people.list({ page: 9, size: 3 })).toMatchObject({ page: 2, pages: 2 });
    });

    test('one person has chats, dates and gifts', async () => {
        const alice = await app.people.profile(ALICE);
        expect(alice).toMatchObject({
            name: 'Alice Example',
            otherNames: ['Alice Before'],
            messages: 207,
            firstDate: '2020-01-01',
            lastDate: '2022-06-01',
            friend: { current: true, since: '2017-08-09' },
            link: 'https://vk.com/id2002',
        });
        expect(alice.chats.map((c) => [c.id, c.messages])).toEqual([
            [ALICE, 206],
            [TEAM, 1],
        ]);
        expect(alice.gifts).toEqual([
            { text: '', date: '2020-01-01', current: true },
            { text: 'Happy <b>birthday</b>', date: '2018-01-01', current: true },
        ]);
    });

    test('knows former friends, requests and communities', async () => {
        expect((await app.people.profile(BORIS)).friend).toEqual({
            current: false,
            since: '2016-01-02',
        });
        expect(await app.people.profile(CLARA)).toMatchObject({
            messages: 0,
            firstDate: null,
            chats: [],
            friend: null,
            request: true,
        });
        expect(await app.people.profile(SHOP)).toMatchObject({
            subscribed: true,
            link: 'https://vk.com/club5005',
        });
    });

    test('a chat without a message still belongs to its person', async () => {
        const boris = await app.people.profile(BORIS);
        expect(boris.chats.map((c) => [c.id, c.messages])).toEqual([
            [TEAM, 3],
            [BORIS, 0],
        ]);
    });

    test('participants of a chat have no times', async () => {
        const { data } = await loadFeature(app, 'chat', undefined, TEAM);
        for (const person of (data as ChatOverviewData).participants)
            expect(Object.keys(person).sort()).toEqual(['id', 'messages', 'name', 'own']);
        for (const person of await app.people.find('', TEAM))
            expect(Object.keys(person).sort()).toEqual(['id', 'messages', 'name', 'own']);
    });

    test('someone unknown is an error', async () => {
        await expect(app.people.profile(123456)).rejects.toThrow('no such person');
        await expect(app.people.profile(TEAM)).rejects.toThrow('no such person');
    });
});

describe('the archive next to the chats', () => {
    test('has an overview of its sections and files', async () => {
        const overview = await app.archive.overview();
        const counts = Object.fromEntries(overview.sections.map((s) => [s.id, s.entries]));
        expect(counts).toMatchObject({ profile: 2, gifts: 5, likes: 130, comments: 1, music: 1 });
        expect(overview.sections[0]!.id).toBe('profile');
        expect(counts).not.toHaveProperty('wall'); // nothing in it
        expect(overview.files).toEqual({ read: 1, skipped: 1, unknown: 1 });
        expect(overview.unread).toEqual(['profile/new-thing.html']);
    });

    test('dated sections start with the newest', async () => {
        const { entries, total } = await app.archive.section('gifts', {});
        expect(total).toBe(5);
        expect(entries.map((e) => [e.title, e.person, e.date])).toEqual([
            ['Alice Example', ALICE, '2020-01-01'],
            ['Борис Примеров', BORIS, '2019-01-01'],
            ['Alice Before', ALICE, '2018-01-01'],
            ['DELETED', null, '2015-01-01'],
            ['Olga Owner', null, '2014-01-01'], // the owner has no page
        ]);
        expect(entries[1]!.text).toBeNull();
    });

    test('others keep the order of the archive, in pages', async () => {
        const first = await app.archive.section('likes', {});
        expect([first.total, first.page, first.pages]).toEqual([130, 1, 3]);
        expect(first.entries[0]!.link).toBe('https://vk.com/photo1_0');
        const last = await app.archive.section('likes', { page: 3 });
        expect(last.entries.at(-1)!.link).toBe('https://vk.com/photo1_129');
        const behind = await app.archive.section('likes', { page: 9 });
        expect([behind.page, behind.entries.length]).toEqual([3, 10]);
    });

    test('can be filtered by kind or album', async () => {
        const likes = await app.archive.section('likes', { group: 'post' });
        expect(likes.total).toBe(30);
        expect(likes.groups).toEqual([
            { id: 'photo', title: 'photo', entries: 100 },
            { id: 'post', title: 'post', entries: 30 },
        ]);
        const { groups } = await app.archive.section('music', {});
        expect(groups).toEqual([{ id: '1', title: 'Summer', entries: 1 }]);
    });

    test('can be searched, also in Cyrillic', async () => {
        const found = async (text: string) =>
            (await app.archive.section('comments', { text })).entries.map((e) => e.text);
        expect(await found('ОДИН еще')).toEqual(['Ещё <i>один</i> комментарий']);
        expect(await found('nothing')).toEqual([]);
        expect((await app.archive.section('music', { text: 'summer' })).total).toBe(1);
        expect((await app.archive.section('gifts', { text: 'alice' })).total).toBe(2);
    });

    test('links lead only to web pages', async () => {
        const [odd] = (await app.archive.section('bookmarks', {})).entries;
        expect(odd).toMatchObject({ title: 'Odd link', link: null });
        const [comment] = (await app.archive.section('comments', {})).entries;
        expect(comment!.attachments).toEqual([
            { title: 'Photo', link: 'https://vk.com/photo5_6' },
            { title: 'Bad', link: null },
        ]);
    });

    test('what the newest archive no longer has is kept apart', async () => {
        const now = await app.archive.section('comments', {});
        expect([now.total, now.old, now.entries.map((e) => e.current)]).toEqual([1, 1, [true]]);
        const old = await app.archive.section('comments', { old: true });
        expect([old.total, old.old, old.entries.map((e) => e.text)]).toEqual([1, 1, ['Gone']]);
        expect(old.entries[0]!.current).toBe(false);
        const { sections } = await app.archive.overview();
        expect(sections.find((s) => s.id === 'comments')).toMatchObject({ entries: 1, old: 1 });
        // Only old ones: the section must still be found.
        expect(sections.find((s) => s.id === 'stories')).toMatchObject({ entries: 0, old: 1 });
    });

    test('contact fields are named without a value', async () => {
        const { entries } = await app.archive.section('profile', {});
        expect(entries.map((e) => [e.title, e.text, e.hidden])).toEqual([
            ['City', 'Minsk', false],
            ['Mobile', '', true],
        ]);
    });
});

test('a rewritten copy is served with its new size', async () => {
    const enriched = { path: 'copy.jpg', sha256: 'a' };
    const file = { sha256: 'f', size: 1, ext: 'jpg', mediaType: '', original: 'x', enriched };
    const service = new MediaService(
        { file: () => file } as unknown as App['mediaList'],
        app.storage,
        app.media.thumbs,
        { preferEnriched: true },
    );
    for (const [sha256, size] of [
        ['a', 10],
        ['b', 25],
    ] as const) {
        writeFileSync(join(fixture.storage, 'copy.jpg'), new Uint8Array(size));
        enriched.sha256 = sha256;
        expect((await service.source('f')).source).toMatchObject({ size, etag: sha256 });
    }
});

describe('thumbnails', () => {
    test.skipIf(process.platform !== 'linux')(
        'of large pictures are made one at a time, to save memory',
        async () => {
            const picture = join(root, 'large.jpg');
            const run = async (code: string) => {
                const child = Bun.spawn([process.execPath, '-e', code, picture], {
                    cwd: import.meta.dir,
                    stdout: 'pipe',
                });
                return (await new Response(child.stdout).text()).trim();
            };
            await run(`await require('sharp')({
                create: { width: 9000, height: 9000, channels: 3, background: 'red' },
            }).jpeg({ progressive: true }).toFile(process.argv.at(-1));`);
            const peak = await run(`
                const { renderThumbnail } = await import('./thumbs/render.ts');
                const data = await Bun.file(process.argv.at(-1)).bytes();
                await Promise.all([1, 2, 3, 4].map(() => renderThumbnail(data, 320)));
                const status = await Bun.file('/proc/self/status').text();
                console.log(status.split('VmHWM:')[1].trim().split(' ')[0]);`);
            expect(Number(peak)).toBeGreaterThan(0);
            expect(Number(peak)).toBeLessThan(600 * 1024);
        },
        60_000,
    );

    test('are made once, and tell the size of the picture', async () => {
        const [a, b] = await Promise.all([
            app.media.thumbnail(fixture.sha.tall, 320),
            app.media.thumbnail(fixture.sha.tall, 320),
        ]);
        expect(a).toBe(b);
        expect(new TextDecoder().decode(a.slice(8, 12))).toBe('WEBP');
        expect(app.media.thumbs.dimensions(fixture.sha.tall)).toEqual({ width: 600, height: 1000 });
        expect(app.media.thumbs.usage.files).toBe(1);
    });

    test('exist only for pictures', async () => {
        await expect(app.media.thumbnail(fixture.sha.pdf, 320)).rejects.toThrow('no thumbnail');
        await expect(app.media.thumbnail('0'.repeat(64), 320)).rejects.toThrow('no such file');
    });
});

test('an app with new settings shares the cache of thumbnails if the folder is the same', async () => {
    const next = await createApp({ ...app.config, thumbCacheBytes: 12_345 }, app);
    expect(next.thumbs).toBe(app.thumbs);
    expect(next.thumbs.maxBytes).toBe(12_345);
    app.thumbs.maxBytes = app.config.thumbCacheBytes;
    const cacheDir = `${app.config.cacheDir}-other`;
    const other = await createApp({ ...app.config, cacheDir }, app);
    expect(other.thumbs).not.toBe(app.thumbs);
    rmSync(cacheDir, { recursive: true, force: true });
});
