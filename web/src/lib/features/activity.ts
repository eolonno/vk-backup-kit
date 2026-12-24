import type { ChatFacts } from '#lib/server/repositories/snapshot.ts';

/** Messages per day, without gaps. Compact, because an archive can span decades. */
export interface DailyCounts {
    /** Day number (days since 1970-01-01) of the first entry. */
    start: number;
    all: number[];
    own: number[];
}

export interface Rhythm {
    /** `weekday * 24 + hour`; 0 is Monday. */
    counts: number[];
}

export function dailyCounts(chats: readonly Pick<ChatFacts, 'days'>[]): DailyCounts | null {
    let first = Infinity;
    let last = -Infinity;
    for (const { days } of chats)
        for (const day of days.keys()) {
            if (day < first) first = day;
            if (day > last) last = day;
        }
    if (first > last) return null;
    const all = new Array<number>(last - first + 1).fill(0);
    const own = new Array<number>(last - first + 1).fill(0);
    for (const { days } of chats)
        for (const [day, [total, mine]] of days) {
            all[day - first]! += total;
            own[day - first]! += mine;
        }
    return { start: first, all, own };
}

export function rhythm(chats: readonly Pick<ChatFacts, 'rhythm'>[]): Rhythm {
    const counts = new Array<number>(168).fill(0);
    for (const chat of chats) chat.rhythm.forEach((n, i) => (counts[i]! += n));
    return { counts };
}
