<script lang="ts">
    import FeatureView from '#lib/features/FeatureView.svelte';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();
</script>

<FeatureView
    scope="chat"
    base="/chats/{data.chat.id}/stats"
    id={data.feature.id}
    data={data.feature.data}
/>
