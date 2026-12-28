<script lang="ts">
    import { page } from '$app/state';
    import PageHeader from '#lib/components/shell/PageHeader.svelte';
    import { t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
</script>

<svelte:head><title>{t.app}</title></svelte:head>

<PageHeader><h1 class="font-semibold">{t.app}</h1></PageHeader>
<div class="flex max-w-lg flex-col items-start gap-2 px-6 py-12">
    <p class="figures text-sm text-muted-foreground">{page.status}</p>
    <h2 class="text-xl font-semibold">
        {page.status === 404
            ? t.errors.notFound
            : page.status === 503
              ? t.errors.catalog
              : t.errors.server}
    </h2>
    <p class="text-muted-foreground">
        {#if page.status === 404}
            {t.errors.notFoundHint}
        {:else if page.error?.requestId}
            {t.errors.request(page.error.requestId)}
        {/if}
    </p>
    <!-- A full load: the chat list may be missing after an error. -->
    <a
        href={link('/')}
        data-sveltekit-reload
        class="mt-2 flex min-h-11 items-center font-medium text-primary hover:underline"
    >
        {t.errors.home}
    </a>
</div>
