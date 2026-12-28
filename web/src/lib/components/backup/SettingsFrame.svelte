<!-- What both settings pages share: loading, saving, and the reasons why something did not work. -->
<script lang="ts">
    import { onMount, type Snippet } from 'svelte';
    import { toast } from 'svelte-sonner';
    import { beforeNavigate, invalidateAll } from '$app/navigation';
    import Empty from '#lib/components/common/Empty.svelte';
    import Note from '#lib/components/common/Note.svelte';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { Button } from '#lib/components/ui/button/index.ts';
    import { t } from '#lib/i18n/index.ts';
    import type { SettingsInfo } from '#lib/types/api.ts';
    import { loadSettings, saveSettings, type Change } from '#lib/utils/settings.ts';
    import BackupTabs from './BackupTabs.svelte';

    interface Props {
        access: 'ready' | 'no_worker';
        /** Whether there is something to save. */
        changed: boolean;
        change: () => Change;
        /** Why it cannot be saved like this, or nothing. */
        problem?: () => string;
        /** New settings from the worker. After a save, nothing typed here is kept. */
        onload: (info: SettingsInfo, saved: boolean) => void;
        onreset: () => void;
        /** The whole file is sent, so saving again would undo what somebody else has changed. */
        whole?: boolean;
        children: Snippet<[info: SettingsInfo, disabled: boolean]>;
    }
    let {
        access,
        changed,
        change,
        problem,
        onload,
        onreset,
        whole = false,
        children,
    }: Props = $props();

    let info = $state.raw<SettingsInfo | null>(null);
    let trouble = $state<'asking' | 'away' | 'old' | null>('asking');
    let saving = $state(false);
    /** Why the last change was refused. */
    let refused = $state('');
    let box = $state<HTMLElement>();
    const disabled = $derived(saving || !info?.writable);

    async function load(saved = false): Promise<boolean> {
        try {
            const next = await loadSettings();
            trouble = next ? null : 'old';
            if (next) onload(next, saved);
            info = next;
            return true;
        } catch {
            if (!info) trouble = 'away'; // what was typed stays on the page
            return false;
        }
    }

    onMount(() => {
        if (access === 'ready') void load();
    });

    beforeNavigate(({ cancel, willUnload }) => {
        // The browser asks by itself when the whole page goes away.
        if (changed && (willUnload || !confirm(t.settings.leave))) cancel();
    });

    /** The form shows labels, not keys. The file has the keys. */
    function named(detail: string): string {
        const [key = ''] = /^[a-z_.]+/.exec(detail) ?? [];
        if (whole || !Object.hasOwn(t.settings.fields, key)) return detail;
        const { label } = t.settings.fields[key as keyof typeof t.settings.fields];
        return `${label}${detail.slice(key.length)}`;
    }

    async function save() {
        if (!info || !changed || disabled) return;
        refused = problem?.() ?? '';
        if (refused) return;
        saving = true;
        box?.focus({ preventScroll: true }); // the pressed button turns off
        const answer = await saveSettings(info.version, change());
        if (answer.result === 'saved') {
            toast.success(t.settings.saved);
            if (!(await load(true))) toast.warning(t.settings.reload);
            await invalidateAll(); // such as the time zone of all dates
        } else if (answer.result === 'unsure') {
            refused = t.settings.unsure;
        } else {
            refused =
                t.settings.refused[answer.code]?.(named(answer.detail)) ?? t.settings.refusedOther;
            if (answer.code === 'changed') {
                if (whole) refused = t.settings.advanced.changed;
                else await load();
            }
        }
        saving = false;
    }
</script>

<PageHeader>
    <h1 class="font-semibold">{t.settings.title}</h1>
    {#snippet tools()}<BackupTabs />{/snippet}
</PageHeader>
<div class="min-h-0 flex-1 scroll-pb-48 scrollbar-slim overflow-y-auto">
    {#if access === 'no_worker'}
        <Empty title={t.settings.noWorker.title} hint={t.settings.noWorker.hint} />
    {:else if trouble === 'old'}
        <Empty title={t.settings.old.title} hint={t.settings.old.hint} />
    {:else if trouble === 'away'}
        <Empty title={t.settings.away.title} hint={t.settings.away.hint} />
        <div class="flex justify-center">
            <Button variant="outline" class="h-11 md:h-9" onclick={() => load()}>
                {t.settings.again}
            </Button>
        </div>
    {:else if info}
        <form
            class="page-body py-6 md:py-8"
            onsubmit={(event) => {
                event.preventDefault();
                void save();
            }}
        >
            <div
                bind:this={box}
                tabindex="-1"
                role="group"
                aria-label={t.settings.title}
                class="outline-none"
            >
                {#if !info.writable}
                    <p class="mb-6 max-w-prose rounded-xl border bg-card p-4 text-sm">
                        <Note text={t.settings.readOnly} />
                    </p>
                {/if}
                {@render children(info, disabled)}
            </div>
            <div
                class="sticky bottom-0 mt-8 flex flex-wrap items-center gap-3 border-t bg-background py-3"
            >
                <Button type="submit" class="h-11 md:h-9" disabled={disabled || !changed}>
                    {t.settings.save}
                </Button>
                <Button
                    variant="outline"
                    class="h-11 md:h-9"
                    disabled={saving || !changed}
                    onclick={() => {
                        refused = '';
                        box?.focus({ preventScroll: true });
                        onreset();
                    }}
                >
                    {t.settings.discard}
                </Button>
                <p
                    role="alert"
                    class="min-w-0 flex-1 basis-64 text-sm font-medium wrap-anywhere text-destructive"
                >
                    {refused}
                </p>
            </div>
        </form>
    {:else}
        <noscript><p class="page-body py-6 text-sm">{t.settings.noScript}</p></noscript>
        <p class="page-body py-6 text-sm text-muted-foreground" role="status">{t.nav.loading}</p>
    {/if}
</div>
