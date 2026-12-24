<!-- The shades from "less" to "more" that the calendar and the week grid share. -->
<script lang="ts" module>
    export const SHADES = [
        'var(--color-muted)',
        'color-mix(in oklab, var(--color-primary) 28%, var(--color-muted))',
        'color-mix(in oklab, var(--color-primary) 52%, var(--color-muted))',
        'color-mix(in oklab, var(--color-primary) 76%, var(--color-muted))',
        'var(--color-primary)',
    ];
</script>

<script lang="ts">
    import { t } from '#lib/i18n/index.ts';
</script>

<div class="flex items-center gap-1 text-xs text-muted-foreground" aria-hidden="true">
    <span class="mr-1">{t.stats.less}</span>
    {#each SHADES as shade (shade)}
        <span class="size-3 rounded-[3px]" style="background: {shade}"></span>
    {/each}
    <span class="ml-1">{t.stats.more}</span>
</div>
