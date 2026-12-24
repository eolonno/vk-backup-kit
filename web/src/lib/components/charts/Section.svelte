<script lang="ts">
    import type { Snippet } from 'svelte';

    interface Props {
        title: string;
        hint?: string;
        /** Controls next to the title. */
        tools?: Snippet;
        children: Snippet;
        class?: string;
    }
    let { title, hint, tools, children, class: className = '' }: Props = $props();
</script>

<section class={['min-w-0', className]}>
    <header class="mb-2 flex min-h-11 flex-wrap items-start gap-x-4 gap-y-1">
        <div class="mr-auto">
            <h2 class="text-base font-semibold">{title}</h2>
            {#if hint}<p class="text-sm text-muted-foreground">{hint}</p>{/if}
        </div>
        {#if tools}<div class="flex flex-wrap items-center gap-4">{@render tools()}</div>{/if}
    </header>
    {@render children()}
</section>
