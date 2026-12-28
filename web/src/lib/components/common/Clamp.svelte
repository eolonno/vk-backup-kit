<!-- A text cut after three lines, with a button for the rest if there is more. -->
<script lang="ts">
    import type { Snippet } from 'svelte';
    import { t } from '#lib/i18n/index.ts';

    interface Props {
        /** What the text is about, for the name of the button. */
        of: string;
        children: Snippet;
        class?: string;
    }
    let { of, children, class: className }: Props = $props();

    let open = $state(false);
    let cut = $state(false);

    /** How many letters fit depends on the width and the font, so it has to be measured. */
    function measure(node: HTMLElement) {
        const look = () => {
            if (!open) cut = node.scrollHeight > node.clientHeight + 1;
        };
        const observer = new ResizeObserver(look);
        observer.observe(node);
        void document.fonts.ready.then(look);
        return () => observer.disconnect();
    }
</script>

<p
    class={[className, !open && 'line-clamp-3 [&_a]:focus-visible:-outline-offset-2']}
    {@attach measure}
>
    {@render children()}
</p>
{#if cut}
    <button
        type="button"
        aria-expanded={open}
        aria-label="{open ? t.archive.showLess : t.archive.showAll}: {of}"
        onclick={() => (open = !open)}
        class="min-h-11 font-medium text-primary hover:underline md:min-h-9"
    >
        {open ? t.archive.showLess : t.archive.showAll}
    </button>
{/if}
