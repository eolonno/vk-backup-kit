<!-- The whole `vkbackup.toml`. The worker refuses changes of protected settings. -->
<script lang="ts">
    import SettingsFrame from '#lib/components/backup/SettingsFrame.svelte';
    import Note from '#lib/components/common/Note.svelte';
    import { t } from '#lib/i18n/index.ts';
    import type { SettingsInfo } from '#lib/types/api.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();

    let saved = $state('');
    let draft = $state('');
    /** A text field has only `\n`, so a file from Windows must get its line ends back. */
    let windows = false;
    const changed = $derived(draft !== saved);

    function onload(info: SettingsInfo, afterSave: boolean) {
        const text = info.text ?? '';
        windows = text.includes('\r\n') && !/(?<!\r)\n/.test(text);
        const next = text.replaceAll('\r\n', '\n');
        if (afterSave || !changed) draft = next;
        saved = next;
    }
</script>

<svelte:head><title>{t.settings.advanced.title}</title></svelte:head>

<SettingsFrame
    access={data.access}
    {changed}
    change={() => ({ text: windows ? draft.replaceAll('\n', '\r\n') : draft })}
    {onload}
    onreset={() => (draft = saved)}
    whole
>
    {#snippet children(info, off)}
        {#if info.text === null}
            <p class="max-w-prose text-sm"><Note text={t.settings.advanced.noText} /></p>
        {:else}
            <label for="settings-text" class="block text-base font-semibold">
                {t.settings.advanced.title}
            </label>
            <div id="settings-hint" class="mt-1 mb-4 max-w-prose space-y-2 text-sm">
                <p class="text-muted-foreground"><Note text={t.settings.advanced.hint} /></p>
                <p class="text-muted-foreground"><Note text={t.settings.advanced.hidden} /></p>
            </div>
            <textarea
                id="settings-text"
                aria-describedby="settings-hint"
                bind:value={draft}
                disabled={off}
                rows="28"
                spellcheck="false"
                autocapitalize="off"
                autocomplete="off"
                class="block w-full scrollbar-slim overflow-auto rounded-lg border border-input bg-card p-3 font-mono text-base wrap-anywhere whitespace-pre-wrap [font-variant-ligatures:none] disabled:opacity-60 md:text-sm"
            ></textarea>
        {/if}
    {/snippet}
</SettingsFrame>
