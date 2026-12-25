import { Database } from 'bun:sqlite';
import { describe, expect, test } from 'bun:test';
import type { Catalog } from '../db/catalog.ts';
import type { Snapshot, SnapshotRepository } from '../repositories/snapshot.ts';
import { Clock } from '../time.ts';
import { ArchiveService } from './archive.ts';
import type { PeopleService } from './people.ts';

type Fields = Record<string, string | number | null>;

/** A catalog with nothing but these rows, also with some that `vkbackup` never writes. */
function archive(entries: Fields[], files: [string, string][] = [], timezone = 'UTC') {
    const db = new Database(':memory:');
    db.run(`CREATE TABLE entries(id INTEGER PRIMARY KEY, section TEXT, position INTEGER DEFAULT 0,
        group_id TEXT DEFAULT '', album TEXT DEFAULT '', person_id INTEGER, title TEXT DEFAULT '',
        text TEXT DEFAULT '', url TEXT DEFAULT '', ts INTEGER DEFAULT 0, extra TEXT DEFAULT '',
        attachments TEXT DEFAULT '[]', current INTEGER DEFAULT 1, hidden INTEGER DEFAULT 0)`);
    db.run('CREATE TABLE coverage(name TEXT, state TEXT, entries INTEGER DEFAULT 0)');
    for (const fields of entries) {
        const names = Object.keys(fields);
        db.query(`INSERT INTO entries(${names.join()}) VALUES(${names.map(() => '?').join()})`).run(
            ...Object.values(fields),
        );
    }
    for (const file of files)
        db.query('INSERT INTO coverage(name, state) VALUES(?, ?)').run(...file);
    const snapshots = { get: () => Promise.resolve({ memo: new Map() } as unknown as Snapshot) };
    return new ArchiveService(
        { db } as unknown as Catalog,
        snapshots as unknown as SnapshotRepository,
        { has: () => Promise.resolve(false) } as unknown as PeopleService,
        new Clock(timezone),
    );
}

describe('a damaged row costs only what is damaged', () => {
    test.each(['{', '{}', 'null', '5', '[1, null, ["Only a title"], [1, 2]]'])(
        'attachments %s',
        async (attachments) => {
            const service = archive([{ section: 'comments', text: 'Hi', attachments }]);
            const [entry] = (await service.section('comments', {})).entries;
            expect([entry!.text, entry!.attachments]).toEqual(['Hi', []]);
        },
    );

    test.each(['UTC', 'Europe/Minsk'])('an impossible date in %s', async (timezone) => {
        // The year 987 has three digits, and the browser does not read that.
        const rows = [1e15, -31_000_000_000, -60_000_000_000, -1e15].map((ts) => ({
            section: 'gifts',
            ts,
        }));
        const { entries } = await archive(rows, [], timezone).section('gifts', {});
        expect(entries.map((e) => e.date)).toEqual([null, null, null, null]);
    });

    test('an old date is still a date', async () => {
        const rows = [Date.UTC(1001, 0, 1) / 1000, Date.UTC(1905, 5, 7) / 1000].map((ts) => ({
            section: 'gifts',
            ts,
        }));
        const { entries } = await archive(rows, [], 'UTC').section('gifts', {});
        expect(entries.map((e) => e.date).sort()).toEqual(['1001-01-01', '1905-06-07']);
    });
});

test('nothing of a contact field but its name leaves the catalog', async () => {
    const secret = { text: '1', extra: '2', url: 'https://vk.com/3', attachments: '[["4", ""]]' };
    const service = archive([{ section: 'profile', title: 'Mobile', hidden: 1, ...secret }]);
    const [entry] = (await service.section('profile', {})).entries;
    expect(entry).toMatchObject({ title: 'Mobile', text: '', extra: '', link: null });
    expect(entry!.attachments).toEqual([]);
    expect((await service.section('profile', { text: '1' })).total).toBe(0);
});

test('damaged and unknown files are listed, and any state is counted', async () => {
    const states = ['damaged', 'read', 'unknown', 'constructor', 'read'];
    const { files, unread } = await archive(
        [],
        states.map((state, i) => [`${i}.html`, state]),
    ).overview();
    expect(files).toEqual({ damaged: 1, read: 2, unknown: 1, constructor: 1 } as never);
    expect(unread).toEqual(['0.html', '2.html']);
});

test('the largest group comes first', async () => {
    const groups = ['a', 'b', 'b', 'c', 'c', 'c'].map((group_id) => ({
        section: 'likes',
        group_id,
    }));
    const list = await archive(groups).section('likes', {});
    expect(list.groups.map((g) => g.id)).toEqual(['c', 'b', 'a']);
});
