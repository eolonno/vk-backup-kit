<script lang="ts">
    import Tabs from '#lib/components/common/Tabs.svelte';
    import Gallery from '#lib/components/media/Gallery.svelte';
    import MediaViewer from '#lib/components/media/MediaViewer.svelte';
    import { t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import { Viewer } from '#lib/state/viewer.svelte.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();

    const viewer = new Viewer();
    const FILTERS = [
        { kinds: 'photo,video', label: t.media.all },
        { kinds: 'photo', label: t.mediaKinds.photo },
        { kinds: 'video', label: t.mediaKinds.video },
        { kinds: 'audio', label: t.mediaKinds.audio },
        { kinds: 'other', label: t.mediaKinds.other },
    ];
    const chosen = $derived(data.kinds.join(','));
</script>

<div class="scrollbar-slim overflow-x-auto border-b px-1 md:px-3 md:py-1">
    <Tabs
        label={t.media.filter}
        items={FILTERS.map(({ kinds, label }, i) => ({
            href: link(`/chats/${data.chat.id}/media${i ? `?kind=${kinds}` : ''}`),
            label,
            active: kinds === chosen,
        }))}
    />
</div>
<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto" data-testid="gallery">
    {#key data.page}
        <Gallery
            chat={data.chat.id}
            kinds={data.kinds}
            initial={data.page}
            viewHref={viewer.href}
            onview={viewer.open}
        />
    {/key}
</div>
<MediaViewer
    chat={data.chat.id}
    view={viewer.current}
    nextIs="older"
    onmove={viewer.move}
    onclose={viewer.close}
/>
