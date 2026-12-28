import { link } from '#lib/links.ts';
import type { ApiError, SettingsInfo, SettingValue } from '#lib/types/api.ts';

export type Change = { values: Record<string, SettingValue> } | { text: string };

/** `unsure`: no clear answer, so it may have been saved. */
export type Saved =
    | { result: 'saved' }
    | { result: 'unsure' }
    | { result: 'refused'; code: string; detail: string };

const PATH = '/api/v1/backup/settings';

/** Null if the worker is too old. Throws if it does not answer. */
export async function loadSettings(): Promise<SettingsInfo | null> {
    const response = await fetch(link(PATH), { signal: AbortSignal.timeout(12_000) });
    if (!response.ok) throw new Error(`status ${response.status}`);
    return (await response.json()) as SettingsInfo | null;
}

/** `version` is the one that the visitor has seen, so nothing newer is overwritten. */
export async function saveSettings(version: string, change: Change): Promise<Saved> {
    try {
        const response = await fetch(link(PATH), {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ version, ...change }),
            signal: AbortSignal.timeout(65_000),
        });
        if (response.ok) return { result: 'saved' };
        if (response.status >= 500) return { result: 'unsure' };
        const { error, detail = '' } = (await response.json()) as ApiError;
        return { result: 'refused', code: error, detail };
    } catch {
        return { result: 'unsure' };
    }
}

/** Empty fields and lists mean "not set", so that the default counts. */
export function settled(value: SettingValue | undefined): SettingValue {
    if (value === undefined || value === '' || (Array.isArray(value) && !value.length)) return null;
    return value;
}

export function sameValue(a: SettingValue | undefined, b: SettingValue | undefined): boolean {
    return JSON.stringify(settled(a)) === JSON.stringify(settled(b));
}
