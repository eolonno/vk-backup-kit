<script lang="ts">
    import { onMount, tick } from 'svelte';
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

    /** Why there is no status: not asked yet, no answer, or the login was refused. */
    type Trouble = 'asking' | 'away' | 'login';

    let status = $state.raw<BackupStatus | null>(null);
    let trouble = $state<Trouble | null>('asking');
    let runs = $state.raw<BackupRun[] | null>(null);
    let kinds = $state<Category[]>([]);
    let sending = $state(false);
    /** The job that was asked to stop. */
    let stopping = $state<number | null>(null);
    let card = $state<HTMLElement>();

    /** Numbers of the last request for the status, and of the one that is shown. */
    let asked = 0;
    let shown = 0;
    /** What the worker had done when the history was loaded. */
    let runsOf = '';

    /** After a 401 the page asks nothing more until the user logs in again. */
    let loggedOut = $state(false);
    /**
     * Whether the login has worked here. Not before that: the browser may know the login only for
     * other addresses, and then needs to be asked for it once.
     */
    let loggedIn = false;

    const isLogin = (code: number) => code === 401 || code === 429;

    async function ask(path: string, init: RequestInit = {}): Promise<Response> {
        const headers = new Headers(init.headers);
        if (loggedIn) headers.set('X-No-Login-Window', '1');
        const signal = AbortSignal.timeout(12_000);
        const response = await fetch(`/api/v1/backup${path}`, { ...init, headers, signal });
        if (response.ok) loggedIn = true;
        if (response.status === 401) {
            loggedOut = true;
            [status, trouble] = [null, 'login'];
        }
        return response;
    }

    async function look(): Promise<[BackupStatus | null, Trouble | null]> {
        try {
            const response = await ask('');
            if (isLogin(response.status)) return [null, 'login'];
            if (!response.ok) return [null, 'away'];
            const info = (await response.json()) as BackupInfo;
            return [info.status, info.status ? null : 'away'];
        } catch {
            return [null, 'away'];
        }
    }

    function focusCard() {
        card?.focus({ preventScroll: true });
    }

    async function refresh() {
        const mine = ++asked;
        const [next, problem] = await look();
        // A newer answer is already there, or the login was refused meanwhile.
        if (mine < shown || (loggedOut && next)) return;
        shown = mine;
        const focused = card?.contains(document.activeElement);
        [status, trouble] = [next, problem];
        // A restarted worker counts its jobs from 1 again.
        if (next?.job?.id !== stopping) stopping = null;
        await tick();
        if (focused && !card?.contains(document.activeElement)) focusCard(); // its button is gone
        if (!next) return;
        const now = `${next.state} ${next.lastJob?.id} ${next.lastJob?.finishedAt}`;
        if (now === runsOf) return;
        try {
            const response = await ask('/runs');
            if (!response.ok) return;
            runs = ((await response.json()) as { runs: BackupRun[] }).runs;
            runsOf = now;
        } catch {
            // The next look tries again.
        }
    }

    onMount(() => {
        if (data.access !== 'ready') return;
        let timer: ReturnType<typeof setTimeout>;
        let left = false;
        async function poll() {
            if (!document.hidden && !loggedOut) await refresh();
            if (!left) timer = setTimeout(poll, POLL_MS);
        }
        void poll();
        return () => {
            left = true;
            clearTimeout(timer);
        };
    });

    async function reasonOf(response: Response): Promise<string> {
        if (isLogin(response.status)) return t.backup.troubles.login.title;
        const { error } = (await response.json()) as ApiError;
        const known = t.backup.refused[error];
        return known ?? (response.status < 500 ? t.backup.refusedOther : t.backup.unsure);
    }

    /** Never repeats a request: without a clear answer, the job may have started. */
    async function send(path: 'jobs' | 'stop', body: object): Promise<boolean> {
        sending = true;
        focusCard(); // the pressed button turns off, and would lose the focus
        try {
            const response = await ask(`/${path}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            if (response.ok) {
                card?.scrollIntoView({ block: 'nearest' });
                return true;
            }
            toast.error(await reasonOf(response));
        } catch {
            toast.error(t.backup.unsure);
        } finally {
            if (!loggedOut) await refresh();
            sending = false;
        }
        return false;
    }

    function start(action: JobAction, only: Category[] = []) {
        void send('jobs', only.length ? { action, kinds: only } : { action });
    }

    async function stop() {
        stopping = status?.job?.id ?? null;
        if (!(await send('stop', {}))) stopping = null;
    }

    const resting = $derived(!!status && ['idle', 'waiting', 'failed'].includes(status.state));
    const texts = $derived.by(() => {
        if (!status) return t.backup.troubles[trouble ?? 'away'];
        if (resting && status.job) return t.backup.soon;
        if (status.state === 'failed')
            return t.backup.problems[status.error ?? ''] ?? t.backup.problem;
        return t.backup.states[status.state] ?? t.backup.states.busy!;
    });
    const problem = $derived(
        status ? status.state === 'failed' && !status.job : trouble !== 'asking',
    );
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
        const seconds = (Date.parse(finishedAt ?? '') - Date.parse(startedAt)) / 1000;
        return Number.isFinite(seconds) ? duration(seconds) : '';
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
                bind:this={card}
                tabindex="-1"
                class={[
                    'rounded-xl border bg-card p-5 outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
                    problem && 'border-destructive',
                ]}
                aria-label={t.backup.now}
                data-testid="backup-status"
            >
                <noscript><p class="mb-3 text-sm">{t.backup.noScript}</p></noscript>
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
                    {#if loggedOut}
                        <Button class="h-11 md:h-9" onclick={() => location.reload()}>
                            {t.backup.logIn}
                        </Button>
                    {:else if status?.job}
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
                {:else if status && blocked && !sending}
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

            {#if runs}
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
                                        <td class="py-2 pr-3 figures">
                                            {moment(run.startedAt, zone)}
                                        </td>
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
            {/if}
        </div>
    {/if}
</div>
