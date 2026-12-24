<script lang="ts">
    import { onMount, untrack } from 'svelte';
    import Square from '@lucide/svelte/icons/square';
    import TriangleAlert from '@lucide/svelte/icons/triangle-alert';
    import { toast } from 'svelte-sonner';
    import Section from '#lib/components/charts/Section.svelte';
    import Empty from '#lib/components/common/Empty.svelte';
    import Note from '#lib/components/common/Note.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { Button } from '#lib/components/ui/button/index.ts';
    import { duration, moment, percent, t } from '#lib/i18n/index.ts';
    import type {
        ApiError,
        BackupInfo,
        BackupRun,
        BackupStatus,
        Category,
        JobAction,
    } from '#lib/types/api.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();

    const POLL_MS = 2000;
    /** Types that can have a file behind their link. */
    const KINDS: Category[] = ['photo', 'video', 'voice', 'audio', 'doc', 'other'];

    let status = $state.raw<BackupStatus | null>(untrack(() => data.status));
    let runs = $state.raw<BackupRun[]>(untrack(() => data.runs));
    let kinds = $state<Category[]>([]);
    let sending = $state(false);
    /** The job that was asked to stop. */
    let stopping = $state<number | null>(null);

    async function ask<T>(path: string): Promise<T> {
        const response = await fetch(`/api/v1/backup${path}`, {
            signal: AbortSignal.timeout(12_000),
        });
        if (!response.ok) throw new Error(String(response.status));
        return (await response.json()) as T;
    }

    async function refresh() {
        const before = status;
        try {
            status = (await ask<BackupInfo>('')).status;
        } catch {
            status = null;
            return;
        }
        if (before?.state !== status?.state || before?.lastJob?.id !== status?.lastJob?.id)
            runs = (await ask<{ runs: BackupRun[] }>('/runs').catch(() => ({ runs }))).runs;
    }

    onMount(() => {
        if (data.access !== 'ready') return;
        let timer: ReturnType<typeof setTimeout>;
        let left = false;
        async function poll() {
            if (!document.hidden) await refresh();
            if (!left) timer = setTimeout(poll, POLL_MS);
        }
        timer = setTimeout(poll, POLL_MS);
        return () => {
            left = true;
            clearTimeout(timer);
        };
    });

    /** Never repeats a request: without a clear answer, the job may have started. */
    async function send(path: 'jobs' | 'stop', body: object): Promise<boolean> {
        sending = true;
        try {
            const response = await fetch(`/api/v1/backup/${path}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
                signal: AbortSignal.timeout(12_000),
            });
            if (response.ok) return true;
            const { error } = (await response.json()) as ApiError;
            toast.error(t.backup.refused[error] ?? t.backup.unsure);
        } catch {
            toast.error(t.backup.unsure);
        } finally {
            await refresh();
            sending = false;
        }
        return false;
    }

    function start(action: JobAction, only: Category[] = []) {
        void send('jobs', only.length ? { action, kinds: only } : { action });
    }

    async function stop() {
        const id = status?.job?.id ?? null;
        stopping = id;
        if (!(await send('stop', {}))) stopping = null;
    }

    const texts = $derived.by(() => {
        if (!status) return t.backup.away;
        if (status.state === 'failed')
            return t.backup.problems[status.error ?? ''] ?? t.backup.problem;
        return t.backup.states[status.state] ?? t.backup.states.busy!;
    });
    const problem = $derived(!status || status.state === 'failed');
    const resting = $derived(!!status && ['idle', 'waiting', 'failed'].includes(status.state));
    const blocked = $derived(sending || !resting || !!status?.job);
    const share = $derived(
        status?.progress && status.progress.total > 0
            ? Math.min(1, status.progress.done / status.progress.total)
            : null,
    );
    const zone = $derived(data.info.timezone);

    /** Errors in some files are not a failed run. */
    function tone(result: string): string {
        if (result === 'failed') return 'text-destructive';
        return result === 'errors' ? 'text-amber-700 dark:text-amber-400' : '';
    }

    function took({ startedAt, finishedAt }: BackupRun): string {
        if (!finishedAt) return '';
        return duration((Date.parse(finishedAt) - Date.parse(startedAt)) / 1000);
    }
</script>

<svelte:head><title>{t.backup.title}</title></svelte:head>

{#snippet task(action: JobAction, label: string, hint: string)}
    <div class="flex flex-wrap items-center gap-x-6 gap-y-3 py-4">
        <p class="min-w-56 flex-1 text-sm text-muted-foreground">{hint}</p>
        <Button
            variant="outline"
            class="h-11 md:h-9"
            disabled={blocked}
            onclick={() => start(action)}
        >
            {label}
        </Button>
    </div>
{/snippet}

<PageHeader><h1 class="font-semibold">{t.backup.title}</h1></PageHeader>
<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto">
    {#if data.access === 'no_login'}
        <Empty title={t.backup.noLogin.title} hint={t.backup.noLogin.hint} />
    {:else if data.access === 'no_worker'}
        <Empty title={t.backup.noWorker.title} hint={t.backup.noWorker.hint} />
    {:else}
        <div class="flex max-w-2xl flex-col gap-10 px-4 py-6 md:px-8 md:py-8">
            <section
                class={['rounded-xl border bg-card p-5', problem && 'border-destructive']}
                aria-label={t.backup.now}
                data-testid="backup-status"
            >
                <div class="flex flex-wrap items-start gap-4">
                    <div class="min-w-56 flex-1" role="status" aria-live="polite">
                        <h2
                            class={[
                                'flex items-center gap-2 text-base font-semibold',
                                problem && 'text-destructive',
                            ]}
                        >
                            {#if problem}<TriangleAlert class="size-4.5 shrink-0" />{/if}
                            {texts.title}
                        </h2>
                        {#if texts.hint}
                            <p class="mt-1 text-sm text-muted-foreground">
                                <Note text={texts.hint} />
                            </p>
                        {/if}
                    </div>
                    {#if status?.job}
                        <Button
                            variant="destructive"
                            class="h-11 md:h-9"
                            title={t.backup.stopHint}
                            disabled={stopping === status.job.id}
                            onclick={stop}
                        >
                            <Square />
                            {stopping === status.job.id ? t.backup.stopping : t.backup.stop}
                        </Button>
                    {/if}
                </div>
                {#if status && !resting}
                    <div class="mt-4 flex items-center gap-3">
                        <div
                            class="h-2 flex-1 overflow-hidden rounded-full bg-input"
                            role="progressbar"
                            aria-label={texts.title}
                            aria-valuemin={0}
                            aria-valuemax={100}
                            aria-valuenow={share === null ? undefined : Math.round(share * 100)}
                        >
                            <div
                                class={[
                                    'h-full rounded-full bg-primary transition-[width] duration-500',
                                    share === null && 'w-1/3 animate-pulse',
                                ]}
                                style:width={share === null ? undefined : `${share * 100}%`}
                            ></div>
                        </div>
                        {#if share !== null && status.progress}
                            <span class="figures text-sm" title={percent(share, 1)}>
                                {t.backup.progress(status.progress.done, status.progress.total)}
                            </span>
                        {/if}
                    </div>
                {/if}
                {#if status?.lastJob && !status.job}
                    <p
                        class="mt-3 flex flex-wrap items-baseline gap-x-2 border-t pt-3 text-sm"
                        data-testid="last-job"
                    >
                        <span class="text-muted-foreground">{t.backup.last}:</span>
                        <span>
                            {t.backup.actions[status.lastJob.action] ?? status.lastJob.action}
                        </span>
                        <span class={tone(status.lastJob.result)}>
                            {t.backup.results[status.lastJob.result] ?? status.lastJob.result}
                        </span>
                        <span class="figures whitespace-nowrap text-muted-foreground">
                            {moment(status.lastJob.finishedAt, zone)}
                        </span>
                    </p>
                {:else if blocked && !sending}
                    <p class="mt-3 text-sm text-muted-foreground">{t.backup.wait}</p>
                {/if}
            </section>

            <Section title={t.backup.download} hint={t.backup.downloadHint}>
                <fieldset class="mt-1" disabled={blocked}>
                    <legend class="text-sm font-medium">{t.backup.kinds}</legend>
                    <p class="text-sm text-muted-foreground">{t.backup.allKinds}</p>
                    <div class="mt-2 flex flex-wrap gap-2">
                        {#each KINDS as kind (kind)}
                            <label
                                class="flex h-11 cursor-pointer items-center gap-2 rounded-lg border px-3 text-sm has-checked:border-primary has-checked:text-primary has-focus-visible:ring-3 has-focus-visible:ring-ring/50 has-disabled:cursor-default has-disabled:opacity-50 md:h-9"
                            >
                                <input
                                    type="checkbox"
                                    value={kind}
                                    bind:group={kinds}
                                    class="accent-primary"
                                />
                                {t.categoriesMany[kind]}
                            </label>
                        {/each}
                    </div>
                </fieldset>
                <div class="mt-4 flex flex-wrap items-center gap-2">
                    <Button
                        class="h-11 md:h-9"
                        disabled={blocked}
                        onclick={() => start('fetch', kinds)}
                    >
                        {t.backup.fetch}
                    </Button>
                    <Button
                        variant="outline"
                        class="h-11 md:h-9"
                        disabled={blocked}
                        onclick={() => start('retry', kinds)}
                    >
                        {t.backup.retry}
                    </Button>
                    <Button variant="link" class="h-11 md:h-9" href="/stats/coverage">
                        {t.backup.coverage}
                    </Button>
                </div>
            </Section>

            <Section title={t.backup.care}>
                <div class="divide-y border-y">
                    {@render task('import', t.backup.import, t.backup.importHint)}
                    {@render task('verify', t.backup.verify, t.backup.verifyHint)}
                    {@render task('metadata', t.backup.metadata, t.backup.metadataHint)}
                </div>
            </Section>

            <Section title={t.backup.history}>
                {#if runs.length}
                    <table class="w-full text-sm" data-testid="history">
                        <thead class="text-left text-xs text-muted-foreground">
                            <tr>
                                <th class="pr-3 pb-1 font-medium">{t.backup.command}</th>
                                <th class="pr-3 pb-1 font-medium">{t.backup.startedAt}</th>
                                <th class="hidden pr-3 pb-1 font-medium sm:table-cell">
                                    {t.backup.took}
                                </th>
                                <th class="pb-1 font-medium">{t.backup.result}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {#each runs as run, i (i)}
                                <tr class="border-t">
                                    <td class="py-2 pr-3">
                                        {t.backup.commands[run.command] ?? run.command}
                                    </td>
                                    <td class="py-2 pr-3 figures">{moment(run.startedAt, zone)}</td>
                                    <td class="hidden py-2 pr-3 figures sm:table-cell">
                                        {took(run)}
                                    </td>
                                    <td class={['py-2', tone(run.result)]}>
                                        {t.backup.results[run.result] ?? run.result}
                                    </td>
                                </tr>
                            {/each}
                        </tbody>
                    </table>
                {:else}
                    <p class="text-muted-foreground">{t.backup.none}</p>
                {/if}
            </Section>
        </div>
    {/if}
</div>
