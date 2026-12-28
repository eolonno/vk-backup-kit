import { startOf } from './calendar.ts';

export interface Run {
    id: string;
    command: 'index' | 'fetch' | 'verify' | 'metadata';
    started: string;
    finished: string;
    status: string;
    params: object;
}

const run = (
    command: Run['command'],
    started: string,
    minutes: number,
    status = 'done',
    params: object = {},
): Run => {
    const begin = Date.parse(started);
    const text = (time: number) => new Date(time).toISOString().replace('.000Z', '+00:00');
    // As `new_run_id()` in `src/vkbackup/util.py`, with an end that depends on the date.
    const stamp = started.replace(/[-:]/g, '');
    const end = (Math.imul(begin / 1000, 0x9e3779b1) >>> 8).toString(16).padStart(6, '0');
    return {
        id: `${stamp}-${end}`,
        command,
        started: text(begin),
        finished: text(begin + Math.round(minutes * 60) * 1000),
        status,
        params,
    };
};

const FETCH = { limit: null, max_minutes: null, retry_failed: false, session: false };
const VERIFY = { requeue: false };
const METADATA = { force: false, limit: null };

/** Two archives: one from September, and one from the last evening. Times are in UTC. */
export const RUNS: readonly Run[] = [
    run('index', '2026-09-05T16:02:11Z', 1.4),
    run('fetch', '2026-09-05T16:05:40Z', 41, 'paused: VK asks to slow down (HTTP 429)', FETCH),
    run('fetch', '2026-09-06T07:30:05Z', 96, 'done with errors', FETCH),
    run('metadata', '2026-09-06T09:12:30Z', 2.2, 'done', METADATA),
    run('verify', '2026-09-13T00:00:03Z', 3.7, 'done', VERIFY),
    run('fetch', '2026-09-20T01:00:02Z', 6.5, 'done with errors', { ...FETCH, retry_failed: true }),
    run('verify', '2026-10-11T00:00:02Z', 3.8, 'done', VERIFY),
    run('fetch', '2026-10-25T01:00:04Z', 0.8, 'interrupted', { ...FETCH, retry_failed: true }),
    run('verify', '2026-11-08T00:00:03Z', 3.8, 'done', VERIFY),
    run('index', '2026-11-30T21:04:15Z', 1.6),
    run('fetch', '2026-11-30T21:07:02Z', 24, 'done with errors', FETCH),
    run('metadata', '2026-11-30T21:32:40Z', 1.9, 'done', METADATA),
    run('verify', '2026-11-30T21:36:01Z', 4.1, 'done', VERIFY),
];

const [, firstTry, second] = RUNS as [Run, Run, Run];
const last = RUNS[10]!;
/** The first archive has nothing that was sent later. */
const FIRST_ARCHIVE = startOf('2026-09-05');

/** Which run got a file that was sent at this time. `share` from 0 to 1 is its place in the run. */
export function fetchedBy(ts: number, share: number): { run: Run; at: string } {
    const found = ts >= FIRST_ARCHIVE ? last : share < 0.3 ? firstTry : second;
    const [from, to] = [Date.parse(found.started), Date.parse(found.finished)];
    const time = Math.floor((from + (to - from) * share) / 1000) * 1000;
    return { run: found, at: new Date(time).toISOString().replace('.000Z', '+00:00') };
}
