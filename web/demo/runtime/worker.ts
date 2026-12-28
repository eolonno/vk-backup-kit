import { CATALOG } from './state.ts';
import { Database } from './sqlite.ts';

/**
 * Plays `vkbackup worker` for the Backup page, with the answers of `src/vkbackup/control.py`.
 *
 * Jobs only take time. They download nothing and leave the data as it is, so a download ends with
 * the same missing files as before. What was started is kept in this browser.
 */

type Action = 'import' | 'fetch' | 'retry' | 'verify' | 'metadata';
interface Request {
    action: Action;
    kinds?: string[];
    chats?: number[];
}
interface Job {
    id: number;
    action: Action;
    started: number;
    /** Seconds until it is done. */
    takes: number;
    total: number;
}
interface Ended {
    id: number;
    action: Action;
    result: string;
    finished: number;
}
interface Run {
    command: string;
    started_at: string;
    finished_at: string | null;
    result: string;
}
interface Rule {
    every: 'day' | 'week' | 'month';
    on?: number;
    time: string;
}
interface Memory {
    jobs: number;
    job: Job | null;
    last: Ended | null;
    runs: Run[];
    schedule: Record<string, Rule>;
    /** Counts the changes of the schedule. */
    changes: number;
}

const STATES: Record<Action, string> = {
    import: 'importing',
    fetch: 'fetching',
    retry: 'fetching',
    verify: 'verifying',
    metadata: 'updating',
};
const RUNS = 10;
const DAY = 86_400_000;
/** The time zone of the data, `VKBACKUP_TIMEZONE`. */
const OFFSET = 3 * 3_600_000;

const STORE = `vkbackup-demo-${new URL('./', self.location.href).pathname}worker`;
const KEY = 'https://worker.invalid/memory';

let memory: Memory | undefined;

async function recall(): Promise<Memory> {
    if (memory) return memory;
    const saved = await (await caches.open(STORE)).match(KEY);
    memory ??= saved
        ? ((await saved.json()) as Memory)
        : {
              jobs: 0,
              job: null,
              last: null,
              runs: [],
              schedule: { verify: { every: 'month', on: 1, time: '04:00' } },
              changes: 0,
          };
    return memory;
}

async function remember(now: Memory): Promise<void> {
    await (await caches.open(STORE)).put(KEY, Response.json(now));
}

let catalog: Database | undefined;
const db = () => (catalog ??= new Database(CATALOG));
const one = (sql: string, ...args: (string | number)[]) =>
    (
        db()
            .query(sql)
            .get(...args) as { n: number }
    ).n;

/** Files that a download would ask for: never tried, and with `retry` also the failed ones. */
function wanted({ action, kinds = [], chats = [] }: Request): number {
    const states = action === 'retry' ? ['pending', 'retryable'] : ['pending'];
    return one(
        `SELECT COUNT(*) AS n FROM attachments a LEFT JOIN results r ON r.att_id = a.att_id
         WHERE a.url IS NOT NULL
         AND COALESCE(r.status, 'pending') IN (SELECT value FROM json_each(?1))
         AND (json_array_length(?2) = 0 OR a.category IN (SELECT value FROM json_each(?2)))
         AND (json_array_length(?3) = 0 OR a.peer_id IN (SELECT value FROM json_each(?3)))`,
        JSON.stringify(states),
        JSON.stringify(kinds),
        JSON.stringify(chats),
    );
}

function begin(request: Request, id: number): Job {
    const { action } = request;
    const files = () => one('SELECT COUNT(*) AS n FROM stored');
    const total =
        action === 'import' ? 0 : STATES[action] === 'fetching' ? wanted(request) : files();
    const takes =
        action === 'import' ? 4 : STATES[action] === 'fetching' ? Math.min(30, 3 + total / 4) : 15;
    return { id, action, started: Date.now(), takes, total };
}

function finish(now: Memory, result: string, finished: number): void {
    const { id, action, started } = now.job!;
    const command = action === 'import' ? 'index' : action === 'retry' ? 'fetch' : action;
    now.job = null;
    now.last = { id, action, result, finished };
    if (result === 'nothing') return;
    now.runs.unshift({
        command,
        started_at: new Date(started).toISOString(),
        finished_at: new Date(finished).toISOString(),
        result,
    });
    now.runs.length = Math.min(now.runs.length, RUNS);
}

/** Jobs have no timer, because the browser can end the service worker at any time. */
async function current(): Promise<Memory> {
    const now = await recall();
    if (!now.job) return now;
    // The clock was set back.
    now.job.started = Math.min(now.job.started, Date.now());
    const end = now.job.started + now.job.takes * 1000;
    if (Date.now() < end) return now;
    const { action, total } = now.job;
    const result =
        action === 'import' || (STATES[action] === 'fetching' && !total)
            ? 'nothing'
            : STATES[action] === 'fetching'
              ? 'errors'
              : 'done';
    finish(now, result, end);
    await remember(now);
    return now;
}

function statusOf({ job, last }: Memory): object {
    const share = job ? Math.min(1, (Date.now() - job.started) / 1000 / job.takes) : 0;
    return {
        version: 'demo',
        state: job ? STATES[job.action] : 'idle',
        error: null,
        progress: job?.total ? { done: Math.floor(share * job.total), total: job.total } : null,
        job: job && { id: job.id, action: job.action },
        last_job: last && {
            id: last.id,
            action: last.action,
            result: last.result,
            finished_at: new Date(last.finished).toISOString(),
        },
        imports: 0,
    };
}

function runsOf({ runs }: Memory): Run[] {
    const older = db()
        .query(
            `SELECT command, started_at, finished_at, status AS result FROM runs
             ORDER BY started_at DESC, run_id DESC LIMIT ${RUNS}`,
        )
        .all() as Run[];
    const known = ['done', 'errors', 'paused', 'stopped', 'failed', 'running'];
    return [...runs, ...older]
        .slice(0, RUNS)
        .map((run) => ({ ...run, result: known.includes(run.result) ? run.result : 'done' }));
}

/** The first time of this rule after now. */
export function nextDue({ every, on, time }: Rule, now: number): string {
    const [hours, minutes] = time.split(':').map(Number) as [number, number];
    const today = Math.floor((now + OFFSET) / DAY);
    for (let day = today; ; day++) {
        const date = new Date(day * DAY);
        const fits =
            every === 'day' ||
            (every === 'week' ? (date.getUTCDay() || 7) === on : date.getUTCDate() === on);
        const due = day * DAY - OFFSET + (hours * 60 + minutes) * 60_000;
        if (fits && due > now) return new Date(due).toISOString();
    }
}

function scheduleOf({ schedule, changes }: Memory): object {
    return {
        schedule: Object.fromEntries(
            Object.entries(schedule).map(([action, rule]) => [action, { on: 0, ...rule }]),
        ),
        next: Object.fromEntries(
            Object.entries(schedule).map(([action, rule]) => [action, nextDue(rule, Date.now())]),
        ),
        timezone: 'UTC+03:00',
        version: String(changes),
    };
}

const refuse = (error: string) => Response.json({ error }, { status: 409 });

/** Answers what `WorkerClient` asks over the socket. It has already checked the requests. */
export async function workerFetch(path: string, init: RequestInit = {}): Promise<Response> {
    const now = await current();
    if (init.method !== 'POST') {
        if (path === '/status') return Response.json(statusOf(now));
        if (path === '/runs') return Response.json({ runs: runsOf(now) });
        if (path === '/schedule') return Response.json(scheduleOf(now));
        return Response.json({ error: 'not_found' }, { status: 404 });
    }
    // The demo has no upload button, and what is sent anyway stays in the browser.
    if (path === '/upload') return refuse('not_writable');
    const body = JSON.parse(String(init.body)) as unknown;
    if (path === '/plan') {
        const files = wanted(body as Request);
        return Response.json({ files, seconds: Math.round(files * 1.5) });
    }
    if (path === '/jobs') {
        if (now.job) return refuse('busy');
        now.job = begin(body as Request, ++now.jobs);
    } else if (path === '/stop') {
        const { id } = body as { id?: number };
        if (!now.job || (id !== undefined && id !== now.job.id)) return refuse('no_job');
        finish(now, 'stopped', Date.now());
    } else if (path === '/schedule') {
        const { schedule, version } = body as { schedule?: Memory['schedule']; version?: string };
        if (version !== undefined && version !== String(now.changes)) return refuse('changed');
        now.schedule = version === undefined ? (body as Memory['schedule']) : schedule!;
        now.changes++;
    } else return Response.json({ error: 'not_found' }, { status: 404 });
    await remember(now);
    return Response.json({ ok: true }, { status: 202 });
}
