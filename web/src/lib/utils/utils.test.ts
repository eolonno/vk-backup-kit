import { describe, expect, test } from 'bun:test';
import type { Message } from '#lib/types/api.ts';
import { bytes, duration, moment, percent, roughTime } from '../i18n/format.ts';
import { busiestYear, calendarYear, perMonth, shadeLimits, shadeOf, yearsOf } from './activity.ts';
import { hue, initials } from './avatar.ts';
import { toRows } from './conversation.ts';
import { matcher } from './filter.ts';
import { groupByMonth } from './months.ts';
import { mosaicRows } from './mosaic.ts';
import { isNotice, plainText, tokenize } from './text.ts';
import { peaksOf } from './waveform.ts';

describe('text', () => {
    test('links end before punctuation', () => {
        expect(tokenize('See https://example.com/a?b=1. (http://x.org/y)')).toEqual([
            { type: 'text', text: 'See ' },
            { type: 'link', text: 'https://example.com/a?b=1', href: 'https://example.com/a?b=1' },
            { type: 'text', text: '. (' },
            { type: 'link', text: 'http://x.org/y', href: 'http://x.org/y' },
            { type: 'text', text: ')' },
        ]);
    });

    test('mentions', () => {
        expect(tokenize('[id7|Anna], hi')[0]).toEqual({
            type: 'mention',
            text: 'Anna',
            href: 'https://vk.com/id7',
        });
        expect(plainText('[club5|Shop]\n  hi')).toBe('Shop hi');
    });

    test('nothing is lost, and only http links are made', () => {
        for (const text of [
            '',
            'javascript:alert(1)',
            '[id7|]',
            '<b>x</b>',
            'https://',
            'http://[x',
        ]) {
            const tokens = tokenize(text);
            expect(tokens.map((token) => token.text).join('')).toBe(text);
            expect(tokens.every((token) => token.type === 'text')).toBe(true);
        }
    });

    test('notices', () => {
        expect(isNotice('Anna Example', 'Anna Example left the chat')).toBe(true);
        expect(isNotice('Anna Example', 'Anna said so')).toBe(false);
        expect(isNotice('Anna', 'Anna said so')).toBe(false);
    });
});

test('messages are grouped by sender within five minutes', () => {
    const message = (ts: number, senderId: number, text = 'x'): Message => ({
        id: String(ts),
        senderId,
        sender: 'Anna Example',
        own: false,
        ts,
        date: '2024-01-01',
        time: '',
        text,
        attachments: [],
    });
    const rows = toRows(
        [
            message(0, 1),
            message(299, 1),
            message(700, 1),
            message(701, 2),
            message(702, 2, 'Anna Example left the chat'),
        ],
        'group',
    );
    expect(rows.map((row) => [row.first, row.last])).toEqual([
        [true, false],
        [false, true],
        [true, true],
        [true, true],
        [true, true],
    ]);
    expect(rows.map((row) => row.day)).toEqual(['2024-01-01', null, null, null, null]);
    expect(rows.at(-1)!.notice).toBe(true);
});

test('people without an id are told apart by their names', () => {
    const message = (ts: number, sender: string | null, own = false): Message => ({
        id: String(ts),
        senderId: null,
        sender,
        own,
        ts,
        date: '2024-01-01',
        time: '',
        text: 'x',
        attachments: [],
    });
    const messages = [
        message(1, 'Anna'),
        message(2, 'Anna'),
        message(3, 'Boris'),
        message(4, null),
        message(5, 'Me', true),
        message(6, 'My old name', true),
    ];
    const starts = toRows(messages, 'group').map((row) => row.first);
    expect(starts).toEqual([true, false, true, true, true, false]);
});

test('albums become rows that use every picture', () => {
    expect(mosaicRows([])).toEqual([]);
    expect(mosaicRows([1.5])).toEqual([1]);
    expect(mosaicRows([0.7, 0.7, 0.7])).toEqual([3]);
    for (let n = 1; n <= 12; n++) {
        const rows = mosaicRows(new Array<number>(n).fill(1.33));
        expect(rows.reduce((a, b) => a + b)).toBe(n);
        if (n > 2) expect(Math.min(...rows)).toBeGreaterThan(1);
    }
});

describe('activity', () => {
    // 2023-12-31 to 2024-01-02
    const activity = { start: 19722, all: [1, 0, 5], own: [1, 0, 2] };

    test('months, years and shades', () => {
        expect(perMonth(activity)).toEqual([
            { month: '2023-12', own: 1, others: 0 },
            { month: '2024-01', own: 2, others: 3 },
        ]);
        expect(yearsOf(activity)).toEqual([2024, 2023]);
        expect(busiestYear(activity)).toBe(2024);
        const limits = shadeLimits([0, 1, 2, 3, 100]);
        expect([0, 1, 2, 3, 100].map((n) => shadeOf(n, limits))).toEqual([0, 1, 2, 3, 4]);
    });

    test('a calendar year', () => {
        const days = calendarYear(activity, 2024);
        expect(days).toHaveLength(366);
        expect(days[0]).toEqual({ iso: '2024-01-01', count: 0, week: 0, weekday: 0 });
        expect(days[1]!.count).toBe(5);
        expect(days[2]!.count).toBeNull();
        expect(days[7]).toMatchObject({ week: 1, weekday: 0 });
    });
});

test('quiet months share a heading within a year', () => {
    const items = ['2021-01', '2020-08', '2020-07', '2020-07', '2020-03', '2019-01'];
    expect(
        groupByMonth(items, (m) => `${m}-01`, 3).map((g) => [g.from, g.to, g.items.length]),
    ).toEqual([
        ['2021-01', '2021-01', 1],
        ['2020-07', '2020-08', 3],
        ['2020-03', '2020-03', 1],
        ['2019-01', '2019-01', 1],
    ]);
});

test('names', () => {
    expect(['Анна Примерова', '🎉 party', '🎉', 'x'].map(initials)).toEqual(['АП', 'P', '#', 'X']);
    expect(hue(2002)).toBe(hue(2002));
    expect(new Set(Array.from({ length: 50 }, (_, i) => hue(i))).size).toBeGreaterThan(6);
    expect(matcher('ёлк ЗЕЛ')('Зелёная Елка')).toBe(true);
    expect(matcher('oak')('Зелёная Елка')).toBe(false);
});

test('numbers', () => {
    expect([0, 999, 1500, 33_700_000_000].map(bytes)).toEqual([
        '0 B',
        '999 B',
        '1.5 KB',
        '33.7 GB',
    ]);
    expect([5, 65, 3700].map(duration)).toEqual(['0:05', '1:05', '1:01:40']);
    expect([percent(0, 0), percent(9999, 10_000), percent(1, 100_000)]).toEqual([
        '0%',
        '99.9%',
        '<0.1%',
    ]);
});

test('a waveform is scaled to its loudest part', () => {
    expect(peaksOf([0, 0, 0.5, -0.5, 0.25, 0.25], 3)).toEqual([0, 1, 0.5]);
    expect(peaksOf([0, 0], 2)).toEqual([0, 0]);
});

test('a point in time is shown in the configured zone', () => {
    const at = '2026-03-04T01:05:00+00:00';
    expect(moment(at, '-03:30')).toBe('3 Mar 2026, 21:35');
    expect(moment(at, '+03:00')).toBe('4 Mar 2026, 04:05');
    expect(moment(at, 'Europe/Berlin')).toBe('4 Mar 2026, 02:05');
    expect(moment('broken', '+03:00')).toBe('');
});

test('an estimate is not more exact than it can be', () => {
    expect([0, 29, 60, 378, 5000, 7300, 90_000, 300_000].map(roughTime)).toEqual([
        'less than a minute',
        'less than a minute',
        'about 1 minute',
        'about 6 minutes',
        'about 83 minutes',
        'about 2 hours',
        'about 25 hours',
        'about 3 days',
    ]);
});
