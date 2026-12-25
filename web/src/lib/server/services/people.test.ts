import { describe, expect, test } from 'bun:test';
import type { ChatKind } from '#lib/types/api.ts';
import type {
    ChatFacts,
    PersonEntry,
    Sender,
    Snapshot,
    SnapshotRepository,
} from '../repositories/snapshot.ts';
import { Clock } from '../time.ts';
import { PeopleService } from './people.ts';

const DAY = 86_400;
const ANN = 11;
const ME = 1;

const sender = (id: number | null, name: string, more: Partial<Sender> = {}): Sender => ({
    id,
    name,
    own: false,
    messages: 1,
    firstTs: DAY,
    lastTs: DAY,
    ...more,
});

const chat = (id: number, kind: ChatKind, title: string, ...senders: Sender[]) =>
    ({
        id,
        kind,
        title,
        lastTs: 0,
        senders: new Map(senders.map((one) => [one.id, one])),
    }) as unknown as ChatFacts;

const entry = (section: string, name: string, more: Partial<PersonEntry> = {}): PersonEntry => ({
    section,
    person: ANN,
    name,
    text: '',
    ts: 0,
    current: true,
    ...more,
});

function people(
    chats: ChatFacts[],
    entries: PersonEntry[] = [],
    owner: number | null = null,
): PeopleService {
    const snapshot = { chats, entries, owner, memo: new Map() } as unknown as Snapshot;
    const snapshots = { get: () => Promise.resolve(snapshot) } as unknown as SnapshotRepository;
    return new PeopleService(snapshots, new Clock('UTC'));
}

const ids = async (service: PeopleService) => (await service.list({})).people.map((p) => p.id);

describe('the owner is not one of the people', () => {
    const gift = entry('gifts', 'Me', { person: ME });

    test('known by their own messages', async () => {
        const group = chat(2_000_000_001, 'group', 'G', sender(ME, 'Me', { own: true }));
        expect(await ids(people([group], [gift]))).toEqual([]);
    });

    test('known by Saved Messages without a message', async () => {
        expect(await ids(people([chat(ME, 'self', 'Saved Messages')], [gift]))).toEqual([]);
    });
});

test('the owner can be known by nothing but the catalog', async () => {
    const own = entry('photo_comments', 'Me', { person: ME });
    expect(await ids(people([], [own, entry('friends', 'Ann')], ME))).toEqual([ANN]);
});

test('a community chat without a word from it belongs to the community', async () => {
    const shop = await people([chat(-5, 'community', 'Shop')]).profile(-5);
    expect([shop.name, shop.chats.length]).toEqual(['Shop', 1]);
});

test('an impossible date costs only itself', async () => {
    const service = people([], [entry('friends', 'Ann', { ts: 1e15 })]);
    const profile = await service.profile(ANN);
    expect(profile.name).toBe('Ann');
    expect(JSON.stringify(profile)).not.toContain('NaN');
});

test('who you follow counts as subscribed', async () => {
    expect((await people([], [entry('idols', 'Ann')]).profile(ANN)).subscribed).toBe(true);
});

test('a page behind the last one is the last one', async () => {
    const list = await people([], [entry('friends', 'Ann')]).list({ page: 9 });
    expect([list.page, list.pages, list.people.length]).toEqual([1, 1, 1]);
});

test('senders without an id are nobody in particular', async () => {
    expect(await ids(people([chat(ANN, 'dm', 'Ann', sender(null, 'Someone'))]))).toEqual([ANN]);
});

describe('names', () => {
    test('of a deleted account give way to the one it had', async () => {
        const service = people(
            [chat(ANN, 'dm', 'DELETED', sender(ANN, 'DELETED', { lastTs: 9 * DAY }))],
            [entry('friends', 'Ann Example')],
        );
        expect(await service.profile(ANN)).toMatchObject({ name: 'Ann Example', otherNames: [] });
    });

    test('stay DELETED if there is no other', async () => {
        const service = people([chat(ANN, 'dm', 'DELETED', sender(ANN, 'DELETED'))]);
        expect(await service.profile(ANN)).toMatchObject({ name: 'DELETED', otherNames: [] });
    });

    test('from a chat win over a later gift, and later ones over earlier ones', async () => {
        const service = people(
            [
                chat(2_000_000_001, 'group', 'G', sender(ANN, 'Ann New', { lastTs: 5 * DAY })),
                chat(2_000_000_002, 'group', 'H', sender(ANN, 'Ann Old', { lastTs: 2 * DAY })),
            ],
            [entry('gifts', 'Ann Gift', { ts: 9 * DAY })],
        );
        const ann = await service.profile(ANN);
        expect([ann.name, ...ann.otherNames]).toEqual(['Ann New', 'Ann Old', 'Ann Gift']);
    });

    test('a chat without a title does not hide a name', async () => {
        for (const title of [`chat ${ANN}`, `#${ANN}`]) {
            const service = people([chat(ANN, 'dm', title)], [entry('gifts', 'Ann Gift')]);
            const { name, otherNames } = await service.profile(ANN);
            expect([name, ...otherNames]).toEqual(['Ann Gift']);
        }
    });

    test('come from the chat if the sender has none', async () => {
        const service = people([chat(ANN, 'dm', 'Ann', sender(ANN, ''))]);
        expect((await service.profile(ANN)).name).toBe('Ann');
    });

    test('are the number if nothing else is known', async () => {
        const service = people([chat(ANN, 'dm', `#${ANN}`)]);
        expect((await service.profile(ANN)).name).toBe(`#${ANN}`);
    });
});

test('the dates span all chats, in any order', async () => {
    const early = chat(2_000_000_001, 'group', 'G', sender(ANN, 'Ann'));
    const late = chat(
        2_000_000_002,
        'group',
        'H',
        sender(ANN, 'Ann', { firstTs: 5 * DAY, lastTs: 9 * DAY }),
    );
    const undated = chat(
        2_000_000_003,
        'group',
        'I',
        sender(ANN, 'Ann', { firstTs: 0, lastTs: 0 }),
    );
    for (const chats of [
        [early, late, undated],
        [undated, late, early],
    ])
        expect(await people(chats).profile(ANN)).toMatchObject({
            firstDate: '1970-01-02',
            lastDate: '1970-01-10',
        });
});
