<!-- Shown until there is a catalog. Opens the chats by itself as soon as there is one. -->
<script lang="ts">
    import { onMount, untrack } from 'svelte';
    import TriangleAlert from '@lucide/svelte/icons/triangle-alert';
    import Note from '#lib/components/common/Note.svelte';
    import LanguageToggle from '#lib/components/shell/LanguageToggle.svelte';
    import ThemeToggle from '#lib/components/shell/ThemeToggle.svelte';
    import { percent, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { SetupInfo } from '#lib/types/api.ts';
    import type { PageProps } from './$types';

    let { data }: PageProps = $props();

    const POLL_MS = 2000;
    let info = $state<SetupInfo>(untrack(() => data.setup));
    let offline = $state(false);

    onMount(() => {
        let timer: ReturnType<typeof setTimeout>;
        let left = false;
        async function poll() {
            try {
                const response = await fetch(link('/api/v1/setup'), {
                    signal: AbortSignal.timeout(10_000),
                });
                if (!response.ok) throw new Error(String(response.status));
                info = (await response.json()) as SetupInfo;
                offline = false;
                if (left) return;
                if (info.catalog === 'ready') {
                    // A full load: the layout has no chats yet. It can take a while, and another
                    // round would start it again.
                    location.replace(link('/'));
                    return;
                }
            } catch {
                offline = true;
            }
            if (!left) timer = setTimeout(poll, POLL_MS);
        }
        timer = setTimeout(poll, POLL_MS);
        return () => {
            left = true;
            clearTimeout(timer);
        };
    });

    const worker = $derived(info.worker);
    const working = $derived(
        !offline &&
            (worker
                ? ['copying', 'importing', 'restoring', 'busy'].includes(worker.state)
                : info.catalog === 'importing'),
    );
    const status = $derived.by(() => {
        if (offline) return { title: t.errors.network, hint: t.setup.offlineHint };
        if (info.catalog === 'broken' && !working) return t.setup.broken;
        if (!worker) return info.catalog === 'importing' ? t.setup.partial : t.setup.manual;
        if (worker.state === 'failed' && worker.stopped) return t.setup.stopped;
        if (worker.state === 'failed' && !worker.badArchive) return t.setup.retrying;
        return t.setup.worker[worker.state];
    });
    const problem = $derived(
        offline ||
            (info.catalog === 'broken' && !working) ||
            (!!worker && ['failed', 'silent'].includes(worker.state)),
    );
    const share = $derived(worker?.progress ?? null);
    const steps = $derived(
        !!worker &&
            !offline &&
            info.catalog !== 'broken' &&
            (worker.state === 'waiting' || (worker.state === 'failed' && worker.badArchive)),
    );
</script>

<svelte:head><title>{t.setup.title} · {t.app}</title></svelte:head>

<div class="min-h-0 flex-1 scrollbar-slim overflow-y-auto">
    <div class="mx-auto flex max-w-xl flex-col gap-8 px-5 py-8 md:py-16">
        <header class="flex items-center gap-2.5 font-semibold">
            <img src={link('/icon.svg')} alt="" class="size-7" />
            {t.app}
            <div class="-mr-3 ml-auto flex items-center"><LanguageToggle /><ThemeToggle /></div>
        </header>
        <div>
            <h1 class="text-2xl font-semibold">{t.setup.title}</h1>
            <p class="mt-2 text-muted-foreground">{t.setup.intro}</p>
        </div>
        <section
            class={['rounded-xl border bg-card p-5', problem && 'border-destructive']}
            data-testid="setup-status"
        >
            <div role="status" aria-live="polite">
                <h2
                    class={[
                        'flex items-center gap-2 text-base font-semibold',
                        problem && 'text-destructive',
                    ]}
                >
                    {#if problem}<TriangleAlert class="size-4.5 shrink-0" />{/if}
                    {status.title}
                </h2>
                <p class="mt-1 text-muted-foreground"><Note text={status.hint} /></p>
            </div>
            {#if working}
                <div class="mt-4 flex items-center gap-3">
                    <div
                        class="h-2 flex-1 overflow-hidden rounded-full bg-input"
                        role="progressbar"
                        aria-label={status.title}
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={share === null ? undefined : Math.round(share * 100)}
                    >
                        <div
                            class={[
                                'h-full rounded-full bg-primary transition-[width] duration-500',
                                share === null && 'w-1/3 animate-pulse',
                            ]}
                            style:width={share === null ? undefined : `${share * 100}%`}
                        ></div>
                    </div>
                    {#if share !== null}<span class="figures text-sm">
                            {percent(share, 1)}
                        </span>{/if}
                </div>
            {/if}
        </section>
        {#if steps}
            <ol class="flex list-decimal flex-col gap-3 pl-5 marker:text-muted-foreground">
                <li class="pl-1">
                    <a
                        href="https://vk.com/data_protection?section=rules&scroll_to_archive=1"
                        target="_blank"
                        rel="noopener noreferrer external"
                        class="font-medium text-primary hover:underline"
                    >
                        {t.setup.request}
                    </a>
                    {t.setup.requestHint}
                </li>
                {#each t.setup.steps as step (step)}
                    <li class="pl-1"><Note text={step} /></li>
                {/each}
            </ol>
        {/if}
    </div>
</div>
