import { z } from 'zod';
import {
    CATEGORIES,
    JOB_ACTIONS,
    PLANNED_ACTIONS,
    type BackupPlan,
    type BackupRun,
    type BackupSchedule,
    type BackupStatus,
    type SettingsInfo,
} from '#lib/types/api.ts';
import { AppError, BadRequest, SettingsError, WorkerError } from '../errors.ts';

/** What `src/vkbackup/control.py` answers. */
const statusSchema = z
    .object({
        version: z.string(),
        state: z.string(),
        error: z.string().nullable(),
        started_at: z.string().nullish(),
        progress: z.object({ done: z.number(), total: z.number() }).nullish(),
        job: z.object({ id: z.number(), action: z.string() }).nullable(),
        last_job: z
            .object({
                id: z.number(),
                action: z.string(),
                result: z.string(),
                finished_at: z.string(),
            })
            .nullable(),
        imports: z.number().nullish(),
    })
    .transform((v): BackupStatus => ({
        version: v.version,
        state: v.state,
        error: v.error,
        startedAt: v.started_at ?? null,
        progress: v.progress ?? null,
        job: v.job,
        lastJob: v.last_job && {
            id: v.last_job.id,
            action: v.last_job.action,
            result: v.last_job.result,
            finishedAt: v.last_job.finished_at,
        },
        imports: v.imports ?? null,
    }));
const runsSchema = z.object({
    runs: z.array(
        z
            .object({
                command: z.string(),
                started_at: z.string(),
                finished_at: z.string().nullable(),
                result: z.string(),
            })
            .transform((v): BackupRun => ({
                command: v.command,
                startedAt: v.started_at,
                finishedAt: v.finished_at,
                result: v.result,
            })),
    ),
});
const okSchema = z.object({ ok: z.literal(true) });
const refusedSchema = z.object({
    error: z.enum([
        'busy',
        'no_catalog',
        'import_unfinished',
        'no_job',
        'plan_failed',
        'not_saved',
        'changed',
        'read_only',
        'bad_settings',
    ]),
});

const uploadRefusedSchema = z.object({
    error: z.enum(['busy', 'not_zip', 'no_space', 'not_writable', 'too_large']),
});

const isDownload = (action: string) => action === 'fetch' || action === 'retry';

/** The worker checks this again. */
const jobSchema = z
    .strictObject({
        action: z.enum(JOB_ACTIONS),
        kinds: z.array(z.enum(CATEGORIES)).max(CATEGORIES.length).optional(),
        /** Never empty: "none" must not become "all". */
        chats: z.array(z.int()).min(1).max(2000).optional(),
    })
    .refine((job) => (!job.kinds?.length && !job.chats) || isDownload(job.action));
const stopSchema = z.strictObject({ id: z.int().optional() });
const planSchema = z.object({ files: z.number(), seconds: z.number() });

const time = z.string().regex(/^(?:[01]\d|2[0-3]):[0-5]\d$/);
/** The worker checks this again. */
const ruleSchema = z.discriminatedUnion('every', [
    z.strictObject({ every: z.literal('day'), time }),
    z.strictObject({ every: z.literal('week'), on: z.int().min(1).max(7), time }),
    z.strictObject({ every: z.literal('month'), on: z.int().min(1).max(28), time }),
]);
const rulesSchema = z.partialRecord(z.enum(PLANNED_ACTIONS), ruleSchema);
const versionedSchema = z.strictObject({ schedule: z.unknown(), version: z.string().max(100) });
const scheduleSchema = z.object({
    schedule: z.partialRecord(
        z.enum(PLANNED_ACTIONS),
        z.object({ every: z.enum(['day', 'week', 'month']), on: z.number(), time: z.string() }),
    ),
    next: z.partialRecord(z.enum(PLANNED_ACTIONS), z.string()),
    timezone: z.string(),
    version: z.string().optional(),
});

const item = z.union([z.string(), z.number()]);
const settingValue = z.union([item, z.boolean(), z.array(item), z.null()]);
const settingsSchema = z.object({
    settings: z.array(
        z.object({
            key: z.string(),
            value: settingValue,
            source: z.enum(['default', 'file', 'environment']),
            variable: z.string().nullable(),
            hidden: z.boolean(),
            editable: z.boolean(),
        }),
    ),
    text: z.string().nullable(),
    version: z.string(),
    writable: z.boolean(),
});
/** The worker decides which settings may change, and checks their values. */
const version = z.string().max(100);
const changeSchema = z.union([
    z.strictObject({ version, values: z.record(z.string(), settingValue) }),
    z.strictObject({ version, text: z.string() }),
]);
const changedSchema = z.object({ ok: z.literal(true), version: z.string() });
const settingRefusedSchema = z.object({
    error: z.enum(['protected', 'locked', 'invalid']),
    detail: z.string(),
});

const MAX_ANSWER = 1e6;

async function readAnswer(response: Response): Promise<unknown> {
    const decoder = new TextDecoder();
    let text = '';
    for await (const chunk of response.body ?? []) {
        text += decoder.decode(chunk, { stream: true });
        if (text.length > MAX_ANSWER) throw new Error('the answer is too long');
    }
    return JSON.parse(text + decoder.decode());
}

/**
 * The same data, but ending it early does not close the connection to the visitor. Otherwise nobody
 * would see why the worker refused a file in the middle. SvelteKit reads the rest after the answer.
 */
function keepOpen(body: ReadableStream<Uint8Array>): ReadableStream<Uint8Array> {
    const reader = body.getReader();
    return new ReadableStream({
        async pull(controller) {
            const { done, value } = await reader.read();
            if (done) controller.close();
            else controller.enqueue(value);
        },
    });
}

/** Talks to `vkbackup worker` over its Unix socket. */
export class WorkerClient {
    constructor(
        private readonly socket: string,
        private readonly timeoutMs = 10_000,
        private readonly planTimeoutMs = 60_000,
    ) {}

    #planning = false;

    status(signal?: AbortSignal): Promise<BackupStatus> {
        return this.#ask('/status', statusSchema, { signal });
    }

    async runs(signal?: AbortSignal): Promise<BackupRun[]> {
        return (await this.#ask('/runs', runsSchema, { signal })).runs;
    }

    async start(job: unknown): Promise<void> {
        const { success, data } = jobSchema.safeParse(job);
        if (!success) throw new BadRequest('unknown job');
        await this.#ask('/jobs', okSchema, { body: data });
    }

    /** How large a download would be. The worker asks VK for nothing. */
    async plan(job: unknown): Promise<BackupPlan> {
        const { success, data } = jobSchema.safeParse(job);
        if (!success || !isDownload(data.action)) throw new BadRequest('unknown download');
        // The worker goes on when the visitor has left, so more of them would only queue up there.
        if (this.#planning) throw new AppError(409, 'plan_busy');
        this.#planning = true;
        const timeout = AbortSignal.timeout(this.planTimeoutMs);
        try {
            return await this.#ask('/plan', planSchema, { body: data, timeout });
        } catch (error) {
            throw timeout.aborted ? new AppError(409, 'plan_slow') : error;
        } finally {
            this.#planning = false;
        }
    }

    /** With an `id` only that job, so that a late click never ends the next one. */
    async stop(which: unknown = {}): Promise<void> {
        const { success, data } = stopSchema.safeParse(which);
        if (!success) throw new BadRequest('unknown job');
        await this.#ask('/stop', okSchema, { body: data });
    }

    /** Null if the worker is older than the site and knows no schedule. */
    async schedule(signal?: AbortSignal): Promise<BackupSchedule | null> {
        return this.#ask('/schedule', scheduleSchema, { signal, missing: null });
    }

    /**
     * Replaces all rules; `{}` turns the schedule off. With `{ schedule, version }` only if nobody
     * has changed them since that version.
     */
    async setSchedule(change: unknown): Promise<void> {
        const versioned = versionedSchema.safeParse(change);
        const rules = versioned.success ? versioned.data.schedule : change;
        const { success, data } = rulesSchema.safeParse(rules);
        // `__proto__` would be left out, and "nothing" turns everything off.
        if (!success || Object.keys(data).length !== Object.keys(rules as object).length)
            throw new BadRequest('unknown schedule');
        const body = versioned.success ? { schedule: data, version: versioned.data.version } : data;
        await this.#ask('/schedule', okSchema, { body });
    }

    /** Null if the worker is older than the site and cannot tell its settings. */
    async settings(signal?: AbortSignal): Promise<SettingsInfo | null> {
        return this.#ask('/settings', settingsSchema, { signal, missing: null });
    }

    /** Single `values` or the whole `text`. Returns the new version of the file. */
    async setSettings(change: unknown): Promise<string> {
        const { success, data } = changeSchema.safeParse(change);
        if (!success) throw new BadRequest('unknown settings');
        // A long file takes the worker some seconds.
        const timeout = AbortSignal.timeout(this.planTimeoutMs);
        return (await this.#ask('/settings', changedSchema, { body: data, timeout })).version;
    }

    /** Passes an archive on without holding it in memory. The worker ends it if it stands still. */
    async upload(
        body: ReadableStream<Uint8Array>,
        size: number,
        signal?: AbortSignal,
    ): Promise<void> {
        try {
            const init = {
                unix: this.socket,
                method: 'POST',
                headers: { 'Content-Type': 'application/zip', 'Content-Length': String(size) },
                body: keepOpen(body),
                duplex: 'half',
                signal,
            };
            const response = await fetch('http://worker/upload', init);
            const answer = await readAnswer(response);
            if (response.status === 409 || response.status === 413) {
                const { error } = uploadRefusedSchema.parse(answer);
                // "busy" alone means a job, and an upload is possible next to one.
                throw new AppError(response.status, error === 'busy' ? 'upload_busy' : error);
            }
            if (!response.ok) throw new Error(`status ${response.status}`);
            okSchema.parse(answer);
        } catch (error) {
            if (error instanceof AppError || signal?.aborted) throw error;
            throw new WorkerError(error);
        }
    }

    async #ask<T, M = never>(
        path: string,
        schema: z.ZodType<T>,
        {
            body,
            signal,
            timeout = AbortSignal.timeout(this.timeoutMs),
            missing,
        }: { body?: object; signal?: AbortSignal; timeout?: AbortSignal; missing?: M },
    ): Promise<T | M> {
        try {
            const response = await fetch(`http://worker${path}`, {
                unix: this.socket,
                signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
                ...(body && {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                }),
            });
            const answer = await readAnswer(response);
            if (response.status === 409) throw new AppError(409, refusedSchema.parse(answer).error);
            if (response.status === 422) {
                const { error, detail } = settingRefusedSchema.parse(answer);
                throw new SettingsError(error, detail);
            }
            if (response.status === 413) throw new AppError(413, 'too_long');
            if (response.status === 404 && missing !== undefined) return missing;
            if (!response.ok) throw new Error(`status ${response.status}`);
            return schema.parse(answer);
        } catch (error) {
            if (error instanceof AppError) throw error;
            throw new WorkerError(error);
        }
    }
}
