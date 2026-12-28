import { expect, test } from 'bun:test';
import { chatsOf, linesOf, numberOf, sameValue } from './setting-values.ts';

test('a list of chats that nobody touched stays exactly as it is', () => {
    for (const list of [['123', 123], ['Fam '], [''], [' a', 'a'], ['two\nlines'], [7, 7], []])
        expect(chatsOf(linesOf(list), list)).toEqual(list);
});

test('a changed list keeps the type of each entry that was there', () => {
    expect(chatsOf('123\n123\nWork', ['123', 123])).toEqual(['123', 123, 'Work']);
    expect(chatsOf('123', ['123', 123])).toEqual(['123']);
    expect(chatsOf(' Fam* \n\n 12 \n-5', ['Fam*'])).toEqual(['Fam*', 12, -5]);
    expect(chatsOf('Fam \nWork', ['Fam '])).toEqual(['Fam ', 'Work']);
    expect(chatsOf('', ['Fam*'])).toBeNull();
});

test('empty fields and missing values are the same', () => {
    expect(sameValue('', null)).toBe(true);
    expect(sameValue([], undefined)).toBe(true);
    expect(sameValue(0, null)).toBe(false);
    expect(sameValue(false, null)).toBe(false);
});

test('numbers may have a comma', () => {
    expect(['1,5', ' 2.5 ', '3', '', '1 000', '1e3', '-1'].map(numberOf)).toEqual([
        1.5,
        2.5,
        3,
        null,
        '1 000',
        '1e3',
        -1,
    ]);
});

test('a number that is not clear stays a text', () => {
    for (const text of ['1,000', '12,500', '9'.repeat(400), '1.2.3', 'abc'])
        expect(numberOf(text)).toBe(text);
    expect(numberOf('0,125')).toBe(0.125);
    expect(numberOf('1.000')).toBe(1);
});
