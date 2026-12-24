<!-- Calls `onvisible` while it is near the visible part of the page. -->
<script lang="ts">
    interface Props {
        onvisible: () => void;
        /** Changes when there is new content, to check again. */
        version: unknown;
    }
    let { onvisible, version }: Props = $props();

    function watch(node: HTMLElement) {
        void version;
        const observer = new IntersectionObserver(
            (entries) => {
                if (entries.some((entry) => entry.isIntersecting)) onvisible();
            },
            { rootMargin: '900px' },
        );
        observer.observe(node);
        return () => observer.disconnect();
    }
</script>

<div {@attach watch} class="h-px"></div>
