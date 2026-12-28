<!-- The pages about the backup and its settings. -->
<script lang="ts">
    import { page } from '$app/state';
    import Tabs from '#lib/components/common/Tabs.svelte';
    import { t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';

    const PAGES = [
        { route: '/backup', label: t.settings.tabs.backup },
        { route: '/backup/settings', label: t.settings.tabs.form },
        { route: '/backup/settings/advanced', label: t.settings.tabs.advanced },
    ] as const;
</script>

<Tabs
    label={t.settings.tabs.label}
    items={PAGES.map(({ route, label }) => ({
        href: link(route),
        label,
        active: page.route.id === route,
    }))}
/>
