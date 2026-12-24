<script lang="ts">
    import Conversation from '#lib/components/chat/Conversation.svelte';
    import MediaViewer from '#lib/components/media/MediaViewer.svelte';
    import { Viewer } from '#lib/state/viewer.svelte.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();

    const viewer = new Viewer();
</script>

{#key data.page}
    <Conversation
        chat={data.chat}
        initial={data.page}
        highlight={data.highlight}
        viewHref={viewer.href}
        onview={viewer.open}
    />
{/key}
<MediaViewer
    chat={data.chat.id}
    view={viewer.current}
    nextIs="newer"
    onmove={viewer.move}
    onclose={viewer.close}
/>
