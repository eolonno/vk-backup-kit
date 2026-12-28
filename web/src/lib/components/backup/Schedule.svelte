<!-- Jobs that the worker starts by itself. Nothing is planned until the user saves something here. -->
<script lang="ts">
    import { tick } from 'svelte';
    import { toast } from 'svelte-sonner';
    import Section from '#lib/components/charts/Section.svelte';
    import { Button } from '#lib/components/ui/button/index.ts';
    import { moment, t, weekday } from '#lib/i18n/index.ts';
    import {
        PLANNED_ACTIONS,
        type BackupSchedule,
        type PlannedAction,
        type ScheduleRules,
    } from '#lib/types/api.ts';

    interface Props {
        ask: (path: string, init?: RequestInit) => Promise<Response>;
        reasonOf: (response: Response) => Promise<string>;
        /** Without the worker nothing can be saved. */
        disabled: boolean;
    }
    let { ask, reasonOf, disabled }: Props = $props();

    type Every = 'never' | 'day' | 'week' | 'month';
    interface Draft {
        every: Every;
        week: number;
        month: number;
        time: string;
    }
    const EVERY: Every[] = ['never', 'day', 'week', 'month'];

    let box = $state<HTMLElement>();
    let saved = $state.raw<BackupSchedule | null>(null);
    let drafts = $state(draftsOf({}));
    let saving = $state(false);
    /** Rows that were changed here and elsewhere. */
    let disputed = $state<PlannedAction[]>([]);
    /** Number of the last request, so that a late answer does not replace a newer one. */
    let asked = 0;

    const labels = { retry: t.backup.retry, verify: t.backup.verify };
    const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
    const rules = $derived(rulesOf(drafts));
    const savedRules = $derived(rulesOf(draftsOf(saved?.schedule ?? {})));
    const changed = $derived(!same(rules, savedRules));
    const complete = $derived(PLANNED_ACTIONS.every((action) => rules[action]?.time !== ''));

    function draftsOf(from: ScheduleRules): Record<PlannedAction, Draft> {
        const draft = (action: PlannedAction): Draft => {
            const rule = from[action];
            return {
                every: rule?.every ?? 'never',
                week: (rule?.every === 'week' && rule.on) || 1,
                month: (rule?.every === 'month' && rule.on) || 1,
                time: rule?.time ?? '03:00',
            };
        };
        return { retry: draft('retry'), verify: draft('verify') };
    }

    function rulesOf(from: Record<PlannedAction, Draft>): ScheduleRules {
        const result: ScheduleRules = {};
        for (const action of PLANNED_ACTIONS) {
            const { every, week, month, time } = from[action];
            if (every === 'day') result[action] = { every, time };
            else if (every !== 'never')
                result[action] = { every, on: every === 'week' ? week : month, time };
        }
        return result;
    }

    type Look = 'same' | 'changed' | 'conflict' | 'failed' | 'late';
    /**
     * Loads the schedule. Rows that the user has changed and not saved yet stay as they are; it is
     * a conflict if one of them was changed elsewhere too.
     */
    async function load(): Promise<Look> {
        const mine = ++asked;
        try {
            const response = await ask('/schedule');
            if (!response.ok) return 'failed';
            const next = (await response.json()) as BackupSchedule | null;
            if (mine !== asked) return 'late';
            const [before, mineNow] = [savedRules, rules];
            const fresh = draftsOf(next?.schedule ?? {});
            const after = rulesOf(fresh);
            const both: PlannedAction[] = [];
            for (const action of PLANNED_ACTIONS) {
                if (same(mineNow[action], before[action])) drafts[action] = fresh[action];
                else if (
                    !same(after[action], before[action]) &&
                    !same(after[action], mineNow[action])
                )
                    both.push(action);
            }
            const focused = document.activeElement;
            const inside = !!box?.contains(focused);
            saved = next;
            disputed = [...disputed.filter((action) => !both.includes(action)), ...both];
            loadedAt = performance.now();
            await tick();
            if (inside && !focused?.isConnected) focusBox(); // its field has gone away
            if (both.length) return 'conflict';
            return same(before, after) ? 'same' : 'changed';
        } catch {
            return mine === asked ? 'failed' : 'late';
        }
    }

    /** What the worker had done when the schedule was loaded. Null if it must be loaded again. */
    let loadedOf: string | null = null;
    /** Not `Date.now()`, because the clock can be set back. */
    let loadedAt = 0;
    let loading = false;
    let failures = 0;
    let waitUntil = 0;

    /** A planned time has passed, for example while another job runs. Not at every look. */
    function outdated(): boolean {
        return (
            performance.now() - loadedAt > 30_000 &&
            Object.values(saved?.next ?? {}).some((iso) => Date.parse(iso) < Date.now())
        );
    }

    /** Called at every look at the worker, with what it does. Loads the schedule if necessary. */
    export async function follow(doing: string) {
        if (loading || saving || performance.now() < waitUntil) return;
        if (doing === loadedOf && !outdated()) return;
        loading = true;
        const look = await load();
        loading = false;
        if (look === 'late') return;
        if (look === 'failed') {
            waitUntil = performance.now() + Math.min(60_000, 2000 * 2 ** failures++);
            return;
        }
        [loadedOf, failures] = [doing, 0];
        if (look === 'conflict') toast.warning(t.backup.scheduleConflict);
    }

    /** Only while it belongs to what is shown. The text has the time of the zone in it already. */
    function nextOf(action: PlannedAction): string {
        const iso = saved?.next[action];
        return iso && same(rules[action], savedRules[action])
            ? moment(`${iso.slice(0, 19)}Z`, 'UTC')
            : '';
    }

    /** What is saved for a row that was changed here too. */
    function elsewhere(action: PlannedAction): string {
        if (!disputed.includes(action) || same(rules[action], savedRules[action])) return '';
        const rule = savedRules[action];
        if (!rule) return t.backup.every.never;
        const day =
            rule.every === 'week'
                ? weekday((rule.on ?? 1) - 1, 'long')
                : rule.every === 'month'
                  ? `${t.backup.day} ${rule.on}`
                  : '';
        return [t.backup.every[rule.every], day, rule.time].filter(Boolean).join(', ');
    }

    async function send() {
        // All rows are sent, so an old page must not bring back or remove what it has not seen.
        const look = await load();
        if (look === 'changed' || look === 'conflict') {
            toast.warning(changed ? t.backup.scheduleConflict : t.backup.scheduleReplaced);
            return;
        }
        if (look !== 'same') {
            toast.error(t.backup.scheduleUnchecked);
            return;
        }
        const sent = rules;
        const version = saved?.version;
        let accepted = false;
        try {
            const response = await ask('/schedule', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(version ? { schedule: sent, version } : sent),
            });
            accepted = response.ok;
            if (accepted) toast.success(t.backup.scheduleSaved);
            else if (response.status < 500) toast.error(await reasonOf(response));
            else toast.error(t.backup.scheduleUnsure);
        } catch {
            toast.error(t.backup.scheduleUnsure);
        }
        if (accepted && saved) {
            // Whatever is different from now on was changed elsewhere.
            saved = { ...saved, schedule: sent, next: {} };
            disputed = [];
        }
        const after = await load();
        if (after === 'failed')
            loadedOf = null; // `follow` tries again
        else if (same(savedRules, sent))
            disputed = []; // it was saved, even without an answer
        else if (accepted && after === 'changed') toast.warning(t.backup.scheduleReplaced);
    }

    function focusBox() {
        box?.focus({ preventScroll: true });
    }

    async function save() {
        saving = true;
        focusBox(); // the pressed button turns off
        await send();
        saving = false;
    }

    const control =
        'h-11 rounded-lg border border-input bg-background px-2 text-sm disabled:opacity-50 md:h-9';
</script>

{#if saved}
    <Section title={t.backup.schedule} hint={t.backup.scheduleHint}>
        <div
            bind:this={box}
            tabindex="-1"
            role="group"
            aria-label={t.backup.schedule}
            class="rounded-lg outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
        >
            <div class="divide-y border-y">
                {#each PLANNED_ACTIONS as action (action)}
                    {const draft = $derived(drafts[action])}
                    {const next = $derived(nextOf(action))}
                    {const other = $derived(elsewhere(action))}
                    <fieldset class="min-w-0 py-4" disabled={disabled || saving}>
                        <legend class="float-left w-full text-sm font-medium">
                            {labels[action]}
                        </legend>
                        <div class="clear-both flex flex-wrap items-end gap-3 pt-2">
                            <label class="flex flex-col gap-1 text-xs text-muted-foreground">
                                {t.backup.often}
                                <select
                                    bind:value={draft.every}
                                    class={[control, 'text-foreground']}
                                >
                                    {#each EVERY as every (every)}
                                        <option value={every}>{t.backup.every[every]}</option>
                                    {/each}
                                </select>
                            </label>
                            {#if draft.every === 'week'}
                                <label class="flex flex-col gap-1 text-xs text-muted-foreground">
                                    {t.backup.day}
                                    <select
                                        bind:value={draft.week}
                                        class={[control, 'text-foreground']}
                                    >
                                        {#each { length: 7 }, i (i)}
                                            <option value={i + 1}>{weekday(i, 'long')}</option>
                                        {/each}
                                    </select>
                                </label>
                            {:else if draft.every === 'month'}
                                <label class="flex flex-col gap-1 text-xs text-muted-foreground">
                                    {t.backup.day}
                                    <select
                                        bind:value={draft.month}
                                        class={[control, 'text-foreground']}
                                    >
                                        {#each { length: 28 }, i (i)}
                                            <option value={i + 1}>{i + 1}</option>
                                        {/each}
                                    </select>
                                </label>
                            {/if}
                            {#if draft.every !== 'never'}
                                <label class="flex flex-col gap-1 text-xs text-muted-foreground">
                                    {t.backup.time}
                                    <input
                                        type="time"
                                        required
                                        bind:value={draft.time}
                                        class={[control, 'text-foreground']}
                                    />
                                </label>
                            {/if}
                        </div>
                        {#if other}
                            <p class="mt-2 figures text-sm">{t.backup.elsewhere(other)}</p>
                        {/if}
                        {#if next}
                            <p class="mt-2 figures text-sm text-muted-foreground">
                                {t.backup.next(next)}
                            </p>
                        {/if}
                    </fieldset>
                {/each}
            </div>
            <div class="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2">
                <Button
                    variant="outline"
                    class="h-11 md:h-9"
                    disabled={disabled || saving || !changed || !complete}
                    onclick={save}
                >
                    {t.backup.save}
                </Button>
                <p class="min-w-0 text-sm wrap-anywhere text-muted-foreground">
                    {t.backup.scheduleZone(saved.timezone)}
                </p>
            </div>
        </div>
    </Section>
{/if}
