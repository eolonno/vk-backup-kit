import { describe, expect, test } from 'bun:test';
import { en } from '#lib/i18n/en.ts';
import {
    bytes,
    chatName,
    compact,
    fullDate,
    longDate,
    monthName,
    monthRange,
    percent,
    roughTime,
    t,
} from '#lib/i18n/index.ts';
import { ru } from '#lib/i18n/ru.ts';
import { inLanguage, languageOf } from './language.ts';

const russian = <T>(work: () => T): T => inLanguage('ru', work);
/** `Intl` separates with spaces that do not break. */
const plain = (text: string) => text.replace(/\s/g, ' ');

describe('the language of a request', () => {
    test('is the choice of the visitor, or else that of the browser', () => {
        expect(languageOf('en', 'ru')).toBe('en');
        expect(languageOf('ru', 'en')).toBe('ru');
        expect(languageOf('xx', 'ru-RU,ru;q=0.9,en;q=0.8')).toBe('ru');
        expect(languageOf(undefined, 'de, en;q=0.5, ru;q=0.8')).toBe('ru');
        expect(languageOf(undefined, 'ru;q=0, de')).toBe('en');
        expect(languageOf(undefined, null)).toBe('en');
    });

    test('does not leak into another one that is answered at the same time', async () => {
        const answer = async (ms: number) => {
            await Bun.sleep(ms);
            return t.nav.search;
        };
        const both = [inLanguage('ru', () => answer(5)), inLanguage('en', () => answer(1))];
        expect(await Promise.all(both)).toEqual(['Поиск', 'Search']);
        expect(t.nav.search).toBe('Search');
    });
});

describe('Russian', () => {
    test('has the right form for every number', () => {
        expect(russian(() => [1, 2, 5, 11, 21, 22, 112].map(ru.chats.messages))).toEqual([
            '1 сообщение',
            '2 сообщения',
            '5 сообщений',
            '11 сообщений',
            '21 сообщение',
            '22 сообщения',
            '112 сообщений',
        ]);
        expect(russian(() => [1, 3, 5, 21].map(ru.archive.pending))).toEqual([
            '1 картинка ещё не скачана',
            '3 картинки ещё не скачаны',
            '5 картинок ещё не скачано',
            '21 картинка ещё не скачана',
        ]);
        expect(russian(() => [60, 300, 7200, 21 * 3600].map(roughTime))).toEqual([
            'около 1 минуты',
            'около 5 минут',
            'около 2 часов',
            'около 21 часа',
        ]);
    });

    test('has its own dates, numbers and units', () => {
        const texts = russian(() => [
            longDate('2026-12-24'),
            fullDate('2026-12-24'),
            monthName('2026-12'),
            monthRange('2020-03', '2020-08'),
            bytes(1_500_000),
            percent(1, 100_000),
            percent(1, 30),
            compact(1500),
        ]);
        expect(texts.map(plain)).toEqual([
            '24 декабря 2026',
            'чт, 24 дек. 2026',
            'Декабрь 2026',
            'Март – август 2020',
            '1,5 МБ',
            '<0,1 %',
            '3,3 %',
            '1,5 тыс.',
        ]);
    });

    test('chats without a title of their own get a translated one', () => {
        const names = () => [
            chatName({ title: 'Saved Messages', kind: 'self' }),
            chatName({ title: 'Saved Messages', kind: 'group' }),
            chatName({ title: 'chat -5', kind: 'community' }),
            chatName({ title: 'chat 5 friends', kind: 'group' }),
        ];
        expect(russian(names)).toEqual(['Избранное', 'Saved Messages', 'чат -5', 'chat 5 friends']);
        expect(names()).toEqual(['Saved Messages', 'Saved Messages', 'chat -5', 'chat 5 friends']);
    });
});

/** Addresses of all texts. TypeScript does not check those in a `Record<string, …>`. */
function paths(value: unknown, at = ''): string[] {
    if (typeof value !== 'object' || value === null) return [at];
    return Object.entries(value).flatMap(([name, inner]) => paths(inner, `${at}/${name}`));
}

test('both languages have the same texts, commands and settings', () => {
    expect(paths(ru).sort()).toEqual(paths(en).sort());
    const code = (value: unknown): unknown => {
        if (typeof value === 'string') return (value.match(/`[^`]*`/g) ?? []).sort();
        if (typeof value !== 'object' || value === null) return null;
        return Object.fromEntries(Object.entries(value).map(([name, v]) => [name, code(v)]));
    };
    expect(code(ru)).toEqual(code(en));
});
