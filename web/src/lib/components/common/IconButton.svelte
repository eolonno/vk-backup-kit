<!-- A 44 px target with a tooltip, as a button or a link. -->
<script lang="ts">
    import type { Component } from 'svelte';
    import * as Tooltip from '#lib/components/ui/tooltip/index.ts';
    import { cn } from '#lib/utils.ts';

    interface Props {
        label: string;
        icon: Component<{ class?: string }>;
        href?: string;
        onclick?: (event: MouseEvent) => void;
        pressed?: boolean;
        class?: string;
        testid?: string;
    }
    let { label, icon: Icon, href, onclick, pressed, class: className, testid }: Props = $props();

    const style = $derived(
        cn(
            'inline-grid size-11 shrink-0 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-accent hover:text-foreground',
            className,
        ),
    );
</script>

<Tooltip.Root>
    <Tooltip.Trigger>
        {#snippet child({ props })}
            {#if href}
                <a {...props} {href} aria-label={label} data-testid={testid} class={style}>
                    <Icon class="size-[1.15rem]" />
                </a>
            {:else}
                <button
                    {...props}
                    type="button"
                    {onclick}
                    aria-label={label}
                    aria-pressed={pressed}
                    data-testid={testid}
                    class={style}
                >
                    <Icon class="size-[1.15rem]" />
                </button>
            {/if}
        {/snippet}
    </Tooltip.Trigger>
    <Tooltip.Content sideOffset={4} side="bottom">{label}</Tooltip.Content>
</Tooltip.Root>
