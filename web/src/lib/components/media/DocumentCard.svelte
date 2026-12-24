<script lang="ts">
    import Download from '@lucide/svelte/icons/download';
    import { downloadUrl } from '#lib/api.ts';
    import { bytes, t } from '#lib/i18n/index.ts';
    import type { MediaFile } from '#lib/types/api.ts';

    let { file }: { file: MediaFile } = $props();

    const HUES: [hue: number, extensions: string[]][] = [
        [27, ['pdf']],
        [250, ['doc', 'docx', 'odt', 'rtf']],
        [150, ['xls', 'xlsx', 'ods', 'csv']],
        [50, ['ppt', 'pptx', 'odp']],
        [90, ['zip', 'rar', '7z', 'gz', 'tar']],
    ];
    const hue = $derived(HUES.find(([, extensions]) => extensions.includes(file.ext))?.[0]);
    const color = $derived(`oklch(var(--avatar-l) ${hue === undefined ? '0 0' : `0.1 ${hue}`})`);
</script>

<a
    href={downloadUrl(file.sha256)}
    download={file.name}
    data-testid="document"
    class="group/doc flex w-72 max-w-full items-center gap-3 rounded-lg p-1 hover:bg-foreground/5"
>
    <span
        class="flex h-12 w-10 shrink-0 items-end rounded-md rounded-tr-xl p-1 font-mono text-[0.625rem] font-semibold text-white uppercase"
        style="background: {color}"
    >
        {file.ext.slice(0, 5)}
    </span>
    <span class="min-w-0 flex-1">
        <span class="block truncate text-sm font-medium">{file.name}</span>
        <span class="figures text-xs opacity-75">{bytes(file.size)}</span>
    </span>
    <Download class="mr-1 size-4 shrink-0 opacity-60 group-hover/doc:opacity-100" />
    <span class="sr-only">{t.media.download}</span>
</a>
