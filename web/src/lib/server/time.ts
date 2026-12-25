const DAY = 86_400;
const OFFSET = /^(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?$/i;

/** An IANA name or `+HH:MM`, or null. Accepts what the Python side does, such as `UTC+3`. */
export function normalizeTimezone(value: string): string | null {
    const zone = value.trim();
    if (/^(utc|gmt|z)$/i.test(zone)) return 'UTC';
    const match = OFFSET.exec(zone);
    if (match) {
        const [, sign, hours, minutes = '00'] = match;
        if (Number(hours) > 14 || Number(minutes) > 59) return null;
        return `${sign}${hours!.padStart(2, '0')}:${minutes}`;
    }
    try {
        return new Intl.DateTimeFormat('en', { timeZone: zone }).resolvedOptions().timeZone;
    } catch {
        return null;
    }
}

const two = (n: number) => String(n).padStart(2, '0');

/** `YYYY-MM-DD` of a day number (days since 1970-01-01). */
export function dayToIso(day: number): string {
    const date = new Date(day * DAY * 1000);
    return `${date.getUTCFullYear()}-${two(date.getUTCMonth() + 1)}-${two(date.getUTCDate())}`;
}

export function isoToDay(iso: string): number {
    return Date.parse(`${iso}T00:00:00Z`) / 1000 / DAY;
}

export function isIsoDate(value: string): boolean {
    return /^\d{4}-\d{2}-\d{2}$/.test(value) && dayToIsoSafe(isoToDay(value)) === value;
}

function dayToIsoSafe(day: number): string | null {
    return Number.isFinite(day) ? dayToIso(day) : null;
}

/** Wall clock times. Fast enough to convert millions of messages. */
export class Clock {
    readonly #fixed: number | null;
    readonly #format: Intl.DateTimeFormat;
    /** UTC day -> offset, or null on days when the clocks change. */
    readonly #days = new Map<number, number | null>();

    constructor(readonly timezone: string) {
        const match = /^([+-])(\d\d):(\d\d)$/.exec(timezone);
        this.#fixed =
            timezone === 'UTC'
                ? 0
                : match
                  ? (match[1] === '-' ? -1 : 1) * (Number(match[2]) * 3600 + Number(match[3]) * 60)
                  : null;
        this.#format = new Intl.DateTimeFormat('en-US', {
            timeZone: this.#fixed === null ? timezone : 'UTC',
            hourCycle: 'h23',
            year: 'numeric',
            month: 'numeric',
            day: 'numeric',
            hour: 'numeric',
            minute: 'numeric',
            second: 'numeric',
        });
    }

    #lookup(ts: number): number {
        const parts: Record<string, number> = {};
        for (const { type, value } of this.#format.formatToParts(ts * 1000))
            parts[type] = Number(value);
        const { year, month, day, hour, minute, second } = parts;
        return Date.UTC(year!, month! - 1, day, hour, minute, second) / 1000 - ts;
    }

    /** Seconds to add to a Unix time to get the local wall clock. */
    offset(ts: number): number {
        if (this.#fixed !== null) return this.#fixed;
        const day = Math.floor(ts / DAY);
        let known = this.#days.get(day);
        if (known === undefined) {
            const start = this.#lookup(day * DAY);
            known = start === this.#lookup((day + 1) * DAY) ? start : null;
            this.#days.set(day, known);
        }
        return known ?? this.#lookup(ts);
    }

    /** Local day number, hour (0-23) and weekday (0 is Monday). */
    parts(ts: number): { day: number; hour: number; weekday: number } {
        const local = ts + this.offset(ts);
        const day = Math.floor(local / DAY);
        return {
            day,
            hour: Math.floor((local - day * DAY) / 3600),
            weekday: (((day + 3) % 7) + 7) % 7,
        };
    }

    date(ts: number): string {
        return dayToIso(Math.floor((ts + this.offset(ts)) / DAY));
    }

    /** Null without a date, or with one that is not between the years 1000 and 3934. */
    dateOrNull(ts: number): string | null {
        return ts && ts > -30_600_000_000 && ts < 62_000_000_000 ? this.date(ts) : null;
    }

    time(ts: number): string {
        const local = ts + this.offset(ts);
        const minutes = Math.floor((((local % DAY) + DAY) % DAY) / 60);
        return `${two(Math.floor(minutes / 60))}:${two(minutes % 60)}`;
    }

    /** Unix time of midnight at the start of a local date. */
    startOf(iso: string): number {
        const midnight = isoToDay(iso) * DAY;
        const guess = midnight - this.offset(midnight);
        return midnight - this.offset(guess);
    }
}
