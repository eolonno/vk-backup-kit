import { z } from 'zod';
import { CATEGORIES, JOB_ACTIONS, type BackupRun, type BackupStatus } from '#lib/types/api.ts';
import { AppError, BadRequest, WorkerError } from '../errors.ts';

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
    error: z.enum(['busy', 'no_catalog', 'import_unfinished', 'no_job']),
});

/** The worker checks this again. */
const jobSchema = z
    .strictObject({
        action: z.enum(JOB_ACTIONS),
        kinds: z.array(z.enum(CATEGORIES)).optional(),
    })
    .refine(({ action, kinds }) => !kinds?.length || ['fetch', 'retry'].includes(action));

/** Talks to `vkbackup worker` over its Unix socket. */
export class WorkerClient {
    constructor(
        private readonly socket: string,
        private readonly timeoutMs = 10_000,
    ) {}

    status(): Promise<BackupStatus> {
        return this.#ask('/status', statusSchema);
    }

    async runs(): Promise<BackupRun[]> {
        return (await this.#ask('/runs', runsSchema)).runs;
    }

    async start(job: unknown): Promise<void> {
        const { success, data } = jobSchema.safeParse(job);
        if (!success) throw new BadRequest('unknown job');
        await this.#ask('/jobs', okSchema, data);
    }

    async stop(): Promise<void> {
        await this.#ask('/stop', okSchema, {});
    }

    async #ask<T>(path: string, schema: z.ZodType<T>, body?: object): Promise<T> {
        try {
            const response = await fetch(`http://worker${path}`, {
                unix: this.socket,
                signal: AbortSignal.timeout(this.timeoutMs),
                ...(body && {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                }),
            });
            const answer: unknown = await response.json();
            if (response.status === 409) throw new AppError(409, refusedSchema.parse(answer).error);
            if (!response.ok) throw new Error(`status ${response.status}`);
            return schema.parse(answer);
        } catch (error) {
            if (error instanceof AppError) throw error;
            throw new WorkerError(error);
        }
    }
}
