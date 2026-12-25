<!-- Jobs that the worker starts by itself. Nothing is planned until the user saves something here. -->
<script lang="ts">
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
        /** Without the worker or the login nothing can be saved. */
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
    /** Number of the last request, so that a late answer does not replace a newer one. */
    let asked = 0;

    const labels = { retry: t.backup.retry, verify: t.backup.verify };
    const rules = $derived(rulesOf(drafts));
    const savedRules = $derived(rulesOf(draftsOf(saved?.schedule ?? {})));
    const changed = $derived(JSON.stringify(rules) !== JSON.stringify(savedRules));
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

    /** Keeps what the user has changed and not saved yet. False if it must be tried again. */
    export async function load(): Promise<boolean> {
        const mine = ++asked;
        try {
            const response = await ask('/schedule');
            if (!response.ok) return false;
            const next = (await response.json()) as BackupSchedule | null;
            if (mine !== asked) return true;
            const keep = changed;
            saved = next;
            if (!keep) drafts = draftsOf(next?.schedule ?? {});
            return true;
        } catch {
            return false;
        }
    }

    /** Only while it belongs to what is shown. The text has the time of the zone in it already. */
    function nextOf(action: PlannedAction): string {
        const iso = saved?.next[action];
        const same = JSON.stringify(rules[action]) === JSON.stringify(savedRules[action]);
        return iso && same ? moment(`${iso.slice(0, 19)}Z`, 'UTC') : '';
    }

    async function save() {
        saving = true;
        box?.focus({ preventScroll: true }); // the pressed button turns off
        try {
            const response = await ask('/schedule', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(rules),
            });
            if (response.ok) toast.success(t.backup.scheduleSaved);
            else if (response.status < 500) toast.error(await reasonOf(response));
            else toast.error(t.backup.scheduleUnsure);
            if (response.status !== 401) await load();
        } catch {
            toast.error(t.backup.scheduleUnsure);
            await load();
        }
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
