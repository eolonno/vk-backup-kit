<!-- Totals in one line of plain definitions, separated by space instead of cards. -->
<script lang="ts">
    interface Props {
        label: string;
        items: { label: string; value: string; note?: string }[];
    }
    let { label, items }: Props = $props();
</script>

<dl
    aria-label={label}
    class="grid grid-cols-2 gap-x-6 gap-y-5 lg:grid-cols-4"
    data-testid="figures"
>
    {#each items as item (item.label)}
        <div>
            <dt class="text-sm text-muted-foreground">{item.label}</dt>
            <dd class="text-xl font-semibold tracking-tight tabular-nums">{item.value}</dd>
            {#if item.note}<dd class="text-sm text-muted-foreground">{item.note}</dd>{/if}
        </div>
    {/each}
</dl>
