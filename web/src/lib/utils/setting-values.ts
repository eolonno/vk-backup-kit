import type { SettingValue } from '#lib/types/api.ts';

/** Empty fields and lists mean "not set", so that the default counts. */
export function settled(value: SettingValue | undefined): SettingValue {
    if (value === undefined || value === '' || (Array.isArray(value) && !value.length)) return null;
    return value;
}

export function sameValue(a: SettingValue | undefined, b: SettingValue | undefined): boolean {
    return JSON.stringify(settled(a)) === JSON.stringify(settled(b));
}

export const linesOf = (list: readonly (string | number)[]): string => list.join('\n');

/**
 * The chats in a text with one in each line. A number is the id of a chat, but an entry of `before`
 * keeps its type and its spaces. An untouched text gives exactly `before`.
 */
export function chatsOf(text: string, before: (string | number)[]): SettingValue {
    if (text === linesOf(before)) return before;
    const left = [...before];
    const take = (line: string) => {
        const at = left.findIndex((entry) => String(entry) === line);
        return at < 0 ? undefined : left.splice(at, 1)[0];
    };
    return settled(
        text
            .split('\n')
            .filter((line) => line.trim())
            .map((line) => {
                const name = line.trim();
                return (
                    take(line) ?? take(name) ?? (/^-?\d{1,15}$/.test(name) ? Number(name) : name)
                );
            }),
    );
}

/**
 * `1,5` is 1.5. What is not clearly a number stays a text, and must not be saved: `1,000` can be 1 or
 * 1000.
 */
export function numberOf(text: string): SettingValue {
    const plain = text.trim();
    const clear = /^-?\d{1,15}(?:[.,]\d{1,15})?$/.test(plain) && !/^-?[1-9]\d*,\d{3}$/.test(plain);
    return clear ? Number(plain.replace(',', '.')) : settled(plain);
}
