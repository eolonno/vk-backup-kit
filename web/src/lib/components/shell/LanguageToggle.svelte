<!-- Offers the other language, by its own name. -->
<script lang="ts">
    import { t } from '#lib/i18n/index.ts';
    import { chooseLanguage, language, LANGUAGE_NAMES, LANGUAGES } from '#lib/i18n/language.ts';
</script>

<div class="flex shrink-0" role="group" aria-label={t.language}>
    {#each LANGUAGES.filter((other) => other !== language()) as other (other)}
        <button
            type="button"
            lang={other}
            title={LANGUAGE_NAMES[other]}
            aria-label="{other.toUpperCase()}, {LANGUAGE_NAMES[other]}"
            onclick={() => chooseLanguage(other)}
            class="size-11 rounded-lg text-xs font-medium text-muted-foreground hover:bg-accent hover:text-foreground lg:size-9"
        >
            {other.toUpperCase()}
        </button>
    {/each}
</div>
