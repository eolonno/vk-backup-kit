<script lang="ts">
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import FeatureView from '#lib/features/FeatureView.svelte';
    import { t } from '#lib/i18n/index.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();
</script>

<svelte:head><title>{t.stats.title}</title></svelte:head>

<PageHeader><h1 class="font-semibold">{t.stats.title}</h1></PageHeader>
<FeatureView scope="archive" base="/stats" id={data.feature.id} data={data.feature.data} />
