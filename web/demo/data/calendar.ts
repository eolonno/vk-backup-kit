/** Dates in the time zone of the archive, +03:00, which has no summer time. */
const OFFSET = 3 * 3600;
const DAY = 86_400;

export const FIRST_DAY = '2024-12-01';
export const LAST_DAY = '2026-11-30';

const two = (value: number) => String(value).padStart(2, '0');

/** Unix time of midnight. */
export const startOf = (day: string): number => Date.parse(`${day}T00:00:00Z`) / 1000 - OFFSET;

/** `2025-06-14T18:05:09+03:00` */
export const iso = (ts: number): string =>
    `${new Date((ts + OFFSET) * 1000).toISOString().slice(0, 19)}+03:00`;

export const dayOf = (ts: number): string => iso(ts).slice(0, 10);

const MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');

/** The way VK writes it, in an English archive. */
export function written(ts: number): string {
    const local = new Date((ts + OFFSET) * 1000);
    const hour = local.getUTCHours();
    const clock = `${hour % 12 || 12}:${two(local.getUTCMinutes())}:${two(local.getUTCSeconds())}`;
    const date = `${local.getUTCDate()} ${MONTHS[local.getUTCMonth()]} ${local.getUTCFullYear()}`;
    return `${clock} ${hour < 12 ? 'am' : 'pm'} on ${date}`;
}

/** Monday is 1. */
export const weekday = (day: string): number => new Date(`${day}T00:00:00Z`).getUTCDay() || 7;

export const month = (day: string): number => Number(day.slice(5, 7));

export const addDays = (day: string, count: number): string =>
    new Date(Date.parse(`${day}T00:00:00Z`) + count * DAY * 1000).toISOString().slice(0, 10);

export function daysBetween(from: string, to: string): string[] {
    const days: string[] = [];
    for (let day = from; day <= to; day = addDays(day, 1)) days.push(day);
    return days;
}

/** Whether nobody is in the office. */
export const isHoliday = (day: string): boolean =>
    weekday(day) > 5 || /-(?:01-0[1-8]|05-0[19]|12-31)$/.test(day);

/** Journeys with little signal: the mountains, the sea, the lakes, and the hut with friends. */
const AWAY: [string, string][] = [
    ['2025-07-12', '2025-07-20'],
    ['2025-08-16', '2025-08-23'],
    ['2026-07-18', '2026-07-25'],
    ['2026-08-10', '2026-08-16'],
];
export const isAway = (day: string): boolean => AWAY.some(([from, to]) => from <= day && day <= to);
