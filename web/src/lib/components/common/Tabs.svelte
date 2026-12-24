<!-- Links that look like tabs. Each one is a page with its own address. -->
<script lang="ts">
    import { cn } from '#lib/utils.ts';

    interface Props {
        label: string;
        items: { href: string; label: string; active: boolean }[];
        class?: string;
    }
    let { label, items, class: className }: Props = $props();
</script>

<nav aria-label={label} class={cn('flex min-w-0 gap-0.5', className)}>
    {#each items as item (item.href)}
        <a
            href={item.href}
            aria-current={item.active ? 'page' : undefined}
            class="flex h-11 items-center rounded-lg px-3 text-sm font-medium whitespace-nowrap text-muted-foreground transition-colors hover:text-foreground aria-[current=page]:text-primary md:h-9 md:aria-[current=page]:bg-accent"
        >
            {item.label}
        </a>
    {/each}
</nav>
