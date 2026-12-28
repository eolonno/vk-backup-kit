/**
 * Numbers and dates. Days arrive from the API as `YYYY-MM-DD` in the configured time zone, so
 * they are formatted as they are, never converted to the time zone of the browser.
 */
import { language, LOCALES, type Language } from './language.ts';

const formatters = new Map<string, Intl.NumberFormat | Intl.DateTimeFormat | Intl.PluralRules>();
/** Making a formatter is slow, so each one is kept. */
function kept<T extends Intl.NumberFormat | Intl.DateTimeFormat | Intl.PluralRules>(
    kind: string,
    options: object,
    make: (locale: string) => T,
): T {
    const locale = LOCALES[language()];
    const key = `${locale} ${kind} ${JSON.stringify(options)}`;
    let formatter = formatters.get(key) as T | undefined;
    if (!formatter) formatters.set(key, (formatter = make(locale)));
    return formatter;
}

const numeric = (n: number, options: Intl.NumberFormatOptions = {}): string =>
    kept('number', options, (locale) => new Intl.NumberFormat(locale, options)).format(n);

export const number = (n: number): string => numeric(n);
export const compact = (n: number): string =>
    numeric(n, { notation: 'compact', maximumFractionDigits: 1 });

/** The form of a word for a whole number. English has two, Russian three: 1, 2 to 4, and 5. */
export function plural(n: number, one: string, few: string, many = few): string {
    const rule = kept('plural', {}, (locale) => new Intl.PluralRules(locale)).select(n);
    return rule === 'one' ? one : rule === 'few' ? few : many;
}

export function count(n: number, one: string, few: string, many = few): string {
    return `${number(n)} ${plural(n, one, few, many)}`;
}

export function percent(part: number, whole: number): string {
    const show = (share: number, digits: number) =>
        numeric(share, { style: 'percent', maximumFractionDigits: digits });
    if (!whole) return show(0, 0);
    const share = part / whole;
    if (share > 0 && share < 0.001) return `<${show(0.001, 1)}`;
    // Never round up to a full score.
    if (share < 1 && share > 0.999) return show(0.999, 1);
    return show(share, share < 0.1 || share > 0.9 ? 1 : 0);
}

const UNITS: Record<Language, string[]> = {
    en: ['B', 'KB', 'MB', 'GB', 'TB'],
    ru: ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'],
};

export function bytes(n: number): string {
    const units = UNITS[language()];
    let unit = 0;
    let value = n;
    while (value >= 999.5 && unit < units.length - 1) {
        value /= 1000;
        unit++;
    }
    const digits = unit && value < 99.95 ? 1 : 0;
    return `${numeric(value, { maximumFractionDigits: digits, useGrouping: false })} ${units[unit]}`;
}

export function duration(seconds: number): string {
    const s = Math.max(0, Math.round(seconds));
    const hours = Math.floor(s / 3600);
    const minutes = Math.floor((s % 3600) / 60);
    const rest = String(s % 60).padStart(2, '0');
    return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}` : `${minutes}:${rest}`;
}

type RoughUnit = 'minute' | 'hour' | 'day';
const ROUGHLY: Record<Language, { short: string; about: (n: number, unit: RoughUnit) => string }> =
    {
        en: {
            short: 'less than a minute',
            about: (n, unit) => `about ${count(n, unit, `${unit}s`)}`,
        },
        ru: {
            short: 'меньше минуты',
            about: (n, unit) => {
                // After "около", the word has the same form for 2 and 5.
                const few = { minute: 'минуты', hour: 'часа', day: 'дня' };
                const many = { minute: 'минут', hour: 'часов', day: 'дней' };
                return `около ${count(n, few[unit], many[unit])}`;
            },
        },
    };

/** `about 6 minutes`, for estimates. */
export function roughTime(seconds: number): string {
    const { short, about } = ROUGHLY[language()];
    const minutes = Math.round(seconds / 60);
    if (minutes < 1) return short;
    if (minutes < 90) return about(minutes, 'minute');
    const hours = Math.round(seconds / 3600);
    return hours < 48 ? about(hours, 'hour') : about(Math.round(seconds / 86_400), 'day');
}

function format(date: Date, options: Intl.DateTimeFormatOptions): string {
    const all = { timeZone: 'UTC', ...options };
    const text = kept('date', all, (locale) => new Intl.DateTimeFormat(locale, all)).format(date);
    // Russian dates end with a short word for "year", which only takes space here.
    return text.replace(/\sг\./, '');
}

/** Russian writes months in lower case, also where a heading starts with one. */
const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

const parse = (iso: string) => new Date(`${iso.length === 7 ? `${iso}-01` : iso}T00:00:00Z`);

/** `24 December 2026` */
export const longDate = (iso: string) =>
    format(parse(iso), { day: 'numeric', month: 'long', year: 'numeric' });
/** `Thu, 24 Dec 2026` */
export const fullDate = (iso: string) =>
    format(parse(iso), { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
/** `24 Dec 2026` */
export const shortDate = (iso: string) =>
    format(parse(iso), { day: 'numeric', month: 'short', year: 'numeric' });
const monthYear = (iso: string) => format(parse(iso), { month: 'long', year: 'numeric' });
/** `December 2026` */
export const monthName = (iso: string) => capital(monthYear(iso));
/** `March – August 2020`, for months of the same year. */
export const monthRange = (from: string, to: string) =>
    `${capital(format(parse(from), { month: 'long' }))} – ${monthYear(to)}`;
/** `Dec` */
export const shortMonth = (iso: string) => format(parse(iso), { month: 'short' });

/** 0 is Monday. */
export const weekday = (index: number, style: 'short' | 'long' = 'short') =>
    format(new Date(Date.UTC(2024, 0, 1 + index)), { weekday: style });

export const hourLabel = (hour: number) => `${String(hour).padStart(2, '0')}:00`;

export function dayIso(day: number): string {
    return new Date(day * 86_400_000).toISOString().slice(0, 10);
}

/** `24 Dec 2026, 18:05`, for a point in time as ISO text, in the configured time zone. */
export function moment(iso: string, zone: string): string {
    const ms = Date.parse(iso);
    if (!Number.isFinite(ms)) return '';
    const fixed = /^([+-])(\d\d):(\d\d)$/.exec(zone);
    const minutes = fixed
        ? (fixed[1] === '-' ? -1 : 1) * (Number(fixed[2]) * 60 + Number(fixed[3]))
        : 0;
    return format(new Date(ms + minutes * 60_000), {
        timeZone: fixed ? 'UTC' : zone,
        day: 'numeric',
        month: 'short',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
    });
}

/** `+03:00` reads better as `UTC+03:00`. */
export const zoneName = (zone: string) => (/^[+-]/.test(zone) ? `UTC${zone}` : zone);
