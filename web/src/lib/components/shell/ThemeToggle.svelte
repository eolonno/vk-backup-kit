<script lang="ts">
    import Moon from '@lucide/svelte/icons/moon';
    import Sun from '@lucide/svelte/icons/sun';
    import IconButton from '#lib/components/common/IconButton.svelte';
    import { t } from '#lib/i18n/index.ts';
    import { theme } from '#lib/state/theme.svelte.ts';
</script>

<div class="flex" role="group" aria-label={t.nav.theme}>
    <IconButton
        label={t.nav.light}
        icon={Sun}
        pressed={theme.current === 'light'}
        onclick={() => theme.choose('light')}
        class="aria-pressed:text-primary"
    />
    <IconButton
        label={t.nav.dark}
        icon={Moon}
        pressed={theme.current === 'dark'}
        onclick={() => theme.choose('dark')}
        class="aria-pressed:text-primary"
    />
</div>
