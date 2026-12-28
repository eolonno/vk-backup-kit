import { beforeEach, expect, test } from 'bun:test';
import { Live } from './live.ts';

let stamp: string;
let settings: { zone: string } | Error;
let built: string[];
let refused: unknown[];
let live: Live<{ zone: string }, { zone: string }>;

beforeEach(() => {
    [stamp, settings, built, refused] = ['1', { zone: 'UTC' }, [], []];
    live = new Live({
        stamp: () => stamp,
        read: () => {
            if (settings instanceof Error) throw settings;
            return settings;
        },
        build: async ({ zone }) => {
            built.push(zone);
            await Bun.sleep(1);
            if (zone === 'broken') throw new Error('cannot build');
            return { zone };
        },
        refused: (error) => refused.push(error),
    });
});

test('is built once for many requests', async () => {
    const all = await Promise.all([live.get(), live.get(), live.get()]);
    expect(new Set(all).size).toBe(1);
    expect(built).toEqual(['UTC']);
});

test('is built again when its settings change', async () => {
    await live.get();
    [stamp, settings] = ['2', { zone: 'Europe/Berlin' }];
    const all = await Promise.all([live.get(), live.get()]);
    expect(all.map(({ zone }) => zone)).toEqual(['Europe/Berlin', 'Europe/Berlin']);
    expect(built).toEqual(['UTC', 'Europe/Berlin']);
});

test('stays the same if the change is about something else', async () => {
    const before = await live.get();
    stamp = '2';
    expect(await live.get()).toBe(before);
    expect(built).toEqual(['UTC']);
});

test('stays the same with wrong settings, and says so once', async () => {
    const before = await live.get();
    [stamp, settings] = ['2', new Error('wrong')];
    expect(await live.get()).toBe(before);
    expect(await live.get()).toBe(before);
    expect(refused).toHaveLength(1);
    [stamp, settings] = ['3', { zone: 'broken' }];
    expect(await live.get()).toBe(before);
    expect(refused).toHaveLength(2);
    [stamp, settings] = ['4', { zone: 'Europe/Berlin' }];
    expect((await live.get()).zone).toBe('Europe/Berlin');
});

test('two quick changes end with the last one', async () => {
    await live.get();
    [stamp, settings] = ['2', { zone: 'A' }];
    const first = live.get();
    [stamp, settings] = ['3', { zone: 'B' }];
    await Promise.all([first, live.get()]);
    expect((await live.get()).zone).toBe('B');
});

test('wrong settings at the start are an error', async () => {
    settings = new Error('wrong');
    await expect(live.get()).rejects.toThrow('wrong');
    expect(refused).toEqual([]);
});

test('the next one is built with the one that it replaces', async () => {
    const given: (string | null)[] = [];
    const chain = new Live<string, string>({
        stamp: () => stamp,
        read: () => `app ${stamp}`,
        build: async (name, present) => {
            given.push(present);
            return name;
        },
        refused: (error) => refused.push(error),
    });
    await chain.get();
    stamp = '2';
    expect(await chain.get()).toBe('app 2');
    expect(given).toEqual([null, 'app 1']);
    expect(refused).toEqual([]);
});
