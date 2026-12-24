<script lang="ts">
    import type { Snippet } from 'svelte';
    import Note from './Note.svelte';

    interface Props {
        title: string;
        hint?: string;
        children?: Snippet;
    }
    let { title, hint, children }: Props = $props();
</script>

<div class="flex max-w-md flex-col items-start gap-2 px-4 py-10 md:px-6">
    <p class="text-base font-medium">{title}</p>
    {#if hint}<p class="text-muted-foreground"><Note text={hint} /></p>{/if}
    {@render children?.()}
</div>
