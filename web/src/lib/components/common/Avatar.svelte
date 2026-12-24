<script lang="ts">
    import { hue, initials } from '#lib/utils/avatar.ts';
    import { cn } from '#lib/utils.ts';

    interface Props {
        id: number;
        name: string;
        class?: string;
    }
    let { id, name, class: className }: Props = $props();
</script>

<span
    class={cn(
        'grid size-10 shrink-0 place-items-center rounded-full text-[0.8125rem] font-semibold tracking-wide text-white select-none',
        className,
    )}
    style="background: oklch(var(--avatar-l) 0.085 {hue(id)})"
    aria-hidden="true"
>
    {initials(name)}
</span>
