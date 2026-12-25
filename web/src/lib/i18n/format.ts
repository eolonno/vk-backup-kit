/**
 * Numbers and dates. Days arrive from the API as `YYYY-MM-DD` in the configured time zone, so
 * they are formatted as they are, never converted to the time zone of the browser.
 */
export const LOCALE = 'en-GB';

const plain = new Intl.NumberFormat(LOCALE);
const compactNumber = new Intl.NumberFormat(LOCALE, {
    notation: 'compact',
    maximumFractionDigits: 1,
});
const plural = new Intl.PluralRules(LOCALE);

export const number = (n: number): string => plain.format(n);
export const compact = (n: number): string => compactNumber.format(n);

export function count(n: number, one: string, other: string): string {
    return `${number(n)} ${plural.select(n) === 'one' ? one : other}`;
}

export function percent(part: number, whole: number): string {
    if (!whole) return '0%';
    const share = part / whole;
    if (share > 0 && share < 0.001) return '<0.1%';
    // Never round up to a full score.
    if (share < 1 && share > 0.999) return '99.9%';
    return new Intl.NumberFormat(LOCALE, {
        style: 'percent',
        maximumFractionDigits: share < 0.1 || share > 0.9 ? 1 : 0,
    }).format(share);
}

export function bytes(n: number): string {
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let unit = 0;
    let value = n;
    while (value >= 999.5 && unit < units.length - 1) {
        value /= 1000;
        unit++;
    }
    return `${value.toFixed(unit && value < 99.95 ? 1 : 0).replace(/\.0$/, '')} ${units[unit]}`;
}

export function duration(seconds: number): string {
    const s = Math.max(0, Math.round(seconds));
    const hours = Math.floor(s / 3600);
    const minutes = Math.floor((s % 3600) / 60);
    const rest = String(s % 60).padStart(2, '0');
    return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}` : `${minutes}:${rest}`;
}

/** `about 6 minutes`, for estimates. */
export function roughTime(seconds: number): string {
    const minutes = Math.round(seconds / 60);
    if (minutes < 1) return 'less than a minute';
    if (minutes < 90) return `about ${count(minutes, 'minute', 'minutes')}`;
    const hours = Math.round(seconds / 3600);
    if (hours < 48) return `about ${count(hours, 'hour', 'hours')}`;
    return `about ${count(Math.round(seconds / 86_400), 'day', 'days')}`;
}

const formats = new Map<string, Intl.DateTimeFormat>();
function format(date: Date, options: Intl.DateTimeFormatOptions): string {
    const key = JSON.stringify(options);
    let formatter = formats.get(key);
    if (!formatter) {
        formatter = new Intl.DateTimeFormat(LOCALE, { timeZone: 'UTC', ...options });
        formats.set(key, formatter);
    }
    return formatter.format(date);
}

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
/** `December 2026` */
export const monthName = (iso: string) => format(parse(iso), { month: 'long', year: 'numeric' });
/** `March – August 2020`, for months of the same year. */
export const monthRange = (from: string, to: string) =>
    `${format(parse(from), { month: 'long' })} – ${monthName(to)}`;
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
