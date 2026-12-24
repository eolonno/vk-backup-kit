<!-- One of our own texts: `commands` in backticks are set as code. -->
<script lang="ts">
    let { text }: { text: string } = $props();
</script>

{#each text.split('`') as part, i (i)}{#if i % 2}<code
            class="rounded bg-muted px-1 py-px font-mono text-[0.88em]"
        >
            {part}
        </code>{:else}{part}{/if}{/each}
