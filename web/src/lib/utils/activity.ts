import { dayIso } from '#lib/i18n/format.ts';
import type { DailyCounts } from '#lib/features/activity.ts';

export interface MonthCount {
    /** `YYYY-MM` */
    month: string;
    own: number;
    others: number;
}

/** Sums per month, including months without messages. */
export function perMonth({ start, all, own }: DailyCounts): MonthCount[] {
    const months: MonthCount[] = [];
    all.forEach((total, i) => {
        const month = dayIso(start + i).slice(0, 7);
        let entry = months.at(-1);
        if (entry?.month !== month) {
            entry = { month, own: 0, others: 0 };
            months.push(entry);
        }
        entry.own += own[i]!;
        entry.others += total - own[i]!;
    });
    return months;
}

/** The year with the most messages. */
export function busiestYear(activity: DailyCounts): number {
    const sums = new Map<number, number>();
    activity.all.forEach((count, i) => {
        const year = Number(dayIso(activity.start + i).slice(0, 4));
        sums.set(year, (sums.get(year) ?? 0) + count);
    });
    return [...sums].reduce((best, entry) => (entry[1] > best[1] ? entry : best))[0];
}

export interface CalendarDay {
    iso: string;
    /** Null outside the time of the archive. */
    count: number | null;
    /** Column (week) and row (weekday, 0 is Monday) in the calendar. */
    week: number;
    weekday: number;
}

export function yearsOf({ start, all }: DailyCounts): number[] {
    const first = Number(dayIso(start).slice(0, 4));
    const last = Number(dayIso(start + all.length - 1).slice(0, 4));
    return Array.from({ length: last - first + 1 }, (_, i) => last - i);
}

export function calendarYear({ start, all }: DailyCounts, year: number): CalendarDay[] {
    const first = Date.UTC(year, 0, 1) / 86_400_000;
    const days = Date.UTC(year + 1, 0, 1) / 86_400_000 - first;
    const lead = (first + 3) % 7; // 1970-01-01 was a Thursday
    return Array.from({ length: days }, (_, i) => ({
        iso: dayIso(first + i),
        count: all[first + i - start] ?? null,
        week: Math.floor((i + lead) / 7),
        weekday: (i + lead) % 7,
    }));
}

/**
 * Limits of the four shades. Quartiles of the days with messages, because a few very busy days
 * would make all others look empty on a linear scale.
 */
export function shadeLimits(counts: readonly number[]): [number, number, number] {
    const sorted = counts.filter(Boolean).sort((a, b) => a - b);
    const at = (share: number) => sorted[Math.floor(share * (sorted.length - 1))] ?? 0;
    return [at(0.25), at(0.5), at(0.8)];
}

export function shadeOf(count: number, limits: readonly number[]): number {
    if (!count) return 0;
    const index = limits.findIndex((limit) => count <= limit);
    return index < 0 ? 4 : index + 1;
}
