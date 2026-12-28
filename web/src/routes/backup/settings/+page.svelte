<script lang="ts">
    import SettingsFrame from '#lib/components/backup/SettingsFrame.svelte';
    import Section from '#lib/components/charts/Section.svelte';
    import { t } from '#lib/i18n/index.ts';
    import {
        CATEGORIES,
        CHAT_KINDS,
        type Setting,
        type SettingsInfo,
        type SettingValue,
    } from '#lib/types/api.ts';
    import { chatsOf, linesOf, numberOf, sameValue, settled } from '#lib/utils/setting-values.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();

    type Key = keyof typeof t.settings.fields;
    type Kind = 'text' | 'number' | 'flag' | 'date' | 'lines' | 'chats' | 'categories';
    const GROUPS: { name: keyof typeof t.settings.groups; fields: [Key, Kind][] }[] = [
        {
            name: 'scope',
            fields: [
                ['scope.attachment_types', 'categories'],
                ['scope.chat_kinds', 'chats'],
                ['scope.include_chats', 'lines'],
                ['scope.exclude_chats', 'lines'],
                ['scope.date_from', 'date'],
                ['scope.date_to', 'date'],
                ['scope.own_uploads_only', 'flag'],
            ],
        },
        {
            name: 'pace',
            fields: [
                ['fetch.interval_s', 'number'],
                ['fetch.jitter_s', 'number'],
                ['fetch.per_host_interval_s', 'number'],
                ['fetch.max_attempts', 'number'],
                ['fetch.max_file_mb', 'number'],
            ],
        },
        {
            name: 'archive',
            fields: [
                ['export.timezone', 'text'],
                ['viewer.timezone', 'text'],
                ['export.owner_name', 'text'],
            ],
        },
        {
            name: 'site',
            fields: [
                ['viewer.thumb_cache_mb', 'number'],
                ['viewer.prefer_enriched', 'flag'],
            ],
        },
    ];
    const KINDS = Object.fromEntries(GROUPS.flatMap(({ fields }) => fields)) as Record<Key, Kind>;
    const KEYS = Object.keys(KINDS) as Key[];

    /** What the fields contain. Lists of chats are texts with one chat in a line. */
    let drafts = $state<Record<string, SettingValue | undefined>>({});
    let saved = $state.raw<Record<string, Setting>>({});

    /** What somebody else has saved in a field that was changed here too. */
    let elsewhere = $state<Record<string, string>>({});

    function fieldOf(key: Key, value: SettingValue): SettingValue {
        if (KINDS[key] === 'lines' && Array.isArray(value)) return linesOf(value);
        return KINDS[key] === 'number' ? String(value ?? '') : value;
    }

    function valueOf(key: Key): SettingValue {
        const draft = drafts[key];
        const before = saved[key]?.value ?? null;
        if (sameValue(draft, fieldOf(key, before))) return before; // not touched
        if (KINDS[key] === 'number') return numberOf(String(draft ?? ''));
        if (KINDS[key] !== 'lines') return settled(draft);
        return chatsOf(String(draft ?? ''), Array.isArray(before) ? before : []);
    }

    function textOf(value: SettingValue): string {
        if (settled(value) === null) return t.settings.nothing;
        if (typeof value === 'boolean') return value ? t.settings.on : t.settings.off;
        return Array.isArray(value) ? value.join(', ') : String(value);
    }

    const isOpen = (setting?: Setting) =>
        !!setting && setting.editable && !setting.hidden && !setting.variable;
    const isChanged = (key: Key) =>
        isOpen(saved[key]) && !sameValue(valueOf(key), saved[key]!.value);
    const isUnclear = (key: Key) =>
        KINDS[key] === 'number' && isChanged(key) && typeof valueOf(key) === 'string';
    const changedKeys = $derived(KEYS.filter(isChanged));

    function onload(info: SettingsInfo, afterSave: boolean) {
        const next = Object.fromEntries(info.settings.map((s) => [s.key, s]));
        // A field that is locked now must not keep a draft, which would replace what nobody sees.
        const keep = afterSave ? [] : changedKeys.filter((key) => isOpen(next[key]));
        const theirs = keep.filter(
            (key) => key in elsewhere || !sameValue(next[key]!.value, saved[key]?.value),
        );
        elsewhere = Object.fromEntries(theirs.map((key) => [key, textOf(next[key]!.value)]));
        for (const key of KEYS)
            if (next[key] && !keep.includes(key)) drafts[key] = fieldOf(key, next[key].value);
        saved = next;
    }

    function reset() {
        elsewhere = {};
        for (const key of KEYS) if (saved[key]) drafts[key] = fieldOf(key, saved[key].value);
    }

    function toggle(key: Key, option: string, on: boolean) {
        const chosen = Array.isArray(drafts[key]) ? drafts[key] : [];
        drafts[key] = on ? [...chosen, option] : chosen.filter((other) => other !== option);
    }

    const control =
        'w-full rounded-lg border border-input bg-background px-2.5 text-base disabled:opacity-50 aria-invalid:border-destructive md:text-sm';
</script>

<svelte:head><title>{t.settings.title}</title></svelte:head>

{#snippet field(key: Key, kind: Kind, off: boolean)}
    {const setting = $derived(saved[key])}
    {#if setting}
        {const texts = $derived(t.settings.fields[key])}
        {const id = $derived(key.replaceAll('.', '-'))}
        {const locked = $derived(off || !isOpen(setting))}
        {const several = $derived(kind === 'categories' || kind === 'chats')}
        <div
            class="min-w-0 py-4"
            role={several ? 'group' : undefined}
            aria-labelledby={several ? `${id}-label` : undefined}
        >
            {#if kind === 'flag'}
                <label class="flex min-h-11 items-center gap-2.5 text-sm font-medium md:min-h-0">
                    <input
                        type="checkbox"
                        id="{id}-field"
                        class="size-4 accent-primary"
                        aria-describedby="{id}-hint"
                        disabled={locked}
                        checked={drafts[key] === true}
                        onchange={(event) => (drafts[key] = event.currentTarget.checked)}
                    />
                    <span id="{id}-label">{texts.label}</span>
                </label>
            {:else if several}
                <p id="{id}-label" class="mb-2 text-sm font-medium">{texts.label}</p>
                <div class="flex flex-wrap gap-2">
                    {#each kind === 'chats' ? CHAT_KINDS : CATEGORIES as option (option)}
                        <label
                            class="flex h-11 cursor-pointer items-center gap-2 rounded-lg border px-3 text-sm has-checked:border-primary has-checked:text-primary has-focus-visible:ring-3 has-focus-visible:ring-ring/50 has-disabled:cursor-default has-disabled:opacity-50 md:h-9"
                        >
                            <input
                                type="checkbox"
                                class="accent-primary"
                                disabled={locked}
                                checked={Array.isArray(drafts[key]) && drafts[key].includes(option)}
                                onchange={(event) =>
                                    toggle(key, option, event.currentTarget.checked)}
                            />
                            {kind === 'chats'
                                ? t.kindTabs[option as (typeof CHAT_KINDS)[number]]
                                : t.categoriesMany[option as (typeof CATEGORIES)[number]]}
                        </label>
                    {/each}
                </div>
            {:else}
                <label id="{id}-label" for="{id}-field" class="mb-2 block text-sm font-medium">
                    {texts.label}
                </label>
                {#if kind === 'lines'}
                    <textarea
                        id="{id}-field"
                        rows="3"
                        class={[control, 'max-w-md py-2']}
                        aria-describedby="{id}-hint"
                        disabled={locked}
                        bind:value={drafts[key]}></textarea>
                {:else if kind === 'number'}
                    <input
                        id="{id}-field"
                        type="text"
                        inputmode="decimal"
                        aria-invalid={isUnclear(key) || undefined}
                        autocomplete="off"
                        class={[control, 'h-11 max-w-40 md:h-9']}
                        aria-describedby="{id}-hint"
                        disabled={locked}
                        bind:value={drafts[key]}
                    />
                {:else}
                    <input
                        id="{id}-field"
                        type={kind}
                        autocomplete="off"
                        class={[control, 'h-11 md:h-9', kind === 'date' ? 'max-w-48' : 'max-w-md']}
                        aria-describedby="{id}-hint"
                        disabled={locked}
                        bind:value={drafts[key]}
                    />
                {/if}
            {/if}
            <p id="{id}-hint" class="mt-1.5 max-w-prose text-sm text-muted-foreground">
                {texts.hint}
                {#if setting.hidden}
                    <span class="block text-foreground">{t.settings.hidden}</span>
                {/if}
                {#if elsewhere[key] && isChanged(key)}
                    <span class="block wrap-anywhere text-foreground">
                        {t.backup.elsewhere(elsewhere[key])}
                    </span>
                {/if}
                {#if setting.variable}
                    <span class="block wrap-anywhere text-foreground">
                        {t.settings.locked(setting.variable)}
                    </span>
                {/if}
            </p>
        </div>
    {/if}
{/snippet}

<SettingsFrame
    access={data.access}
    changed={changedKeys.length > 0}
    change={() => ({
        values: Object.fromEntries(changedKeys.map((key) => [key, valueOf(key)])),
    })}
    problem={() => {
        const key = changedKeys.find(isUnclear);
        return key ? t.settings.notNumber(t.settings.fields[key].label) : '';
    }}
    {onload}
    onreset={reset}
>
    {#snippet children(_info, off)}
        <div class="grid grid-cols-1 items-start gap-x-14 gap-y-10 @4xl:grid-cols-2">
            {#each GROUPS as { name, fields } (name)}
                <Section title={t.settings.groups[name].title} hint={t.settings.groups[name].hint}>
                    <div class="divide-y border-y">
                        {#each fields as [key, kind] (key)}{@render field(key, kind, off)}{/each}
                    </div>
                </Section>
            {/each}
        </div>
    {/snippet}
</SettingsFrame>
