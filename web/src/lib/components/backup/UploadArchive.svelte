<!-- Sends an archive to the worker, which imports it like one from the import folder. -->
<script lang="ts">
    import { onDestroy } from 'svelte';
    import { toast } from 'svelte-sonner';
    import { Button } from '#lib/components/ui/button/index.ts';
    import { percent, t } from '#lib/i18n/index.ts';
    import type { ApiError } from '#lib/types/api.ts';

    interface Props {
        /** Whether the login has worked on this page, so that the browser need not ask for it. */
        quiet: () => boolean;
        onloggedout: () => void;
        onuploaded: () => void;
    }
    let { quiet, onloggedout, onuploaded }: Props = $props();

    let input = $state<HTMLInputElement>();
    let box = $state<HTMLElement>();
    let share = $state<number | null>(null);
    let running: XMLHttpRequest | null = null;

    onDestroy(() => running?.abort());

    /** Not `fetch`: only this tells how much has been sent. */
    function send(file: File): Promise<XMLHttpRequest> {
        return new Promise((resolve, reject) => {
            const request = new XMLHttpRequest();
            running = request;
            request.upload.onprogress = ({ loaded }) => (share = Math.min(1, loaded / file.size));
            request.onload = () => resolve(request);
            request.onerror = () => reject(new Error('network'));
            request.onabort = () => reject(new DOMException('cancelled', 'AbortError'));
            request.open('POST', '/api/v1/backup/upload');
            request.setRequestHeader('Content-Type', 'application/zip');
            if (quiet()) request.setRequestHeader('X-No-Login-Window', '1');
            request.send(file);
        });
    }

    function reasonOf({ status, responseText }: XMLHttpRequest): string {
        if (status === 401 || status === 429) return t.backup.notDone;
        try {
            const { error } = JSON.parse(responseText) as ApiError;
            const known = t.backup.refused[error];
            if (known) return known;
        } catch {
            // A proxy in front of the site answers in its own way.
        }
        return status === 413 ? t.backup.refused.too_large! : t.backup.uploadFailed;
    }

    async function upload(file: File) {
        share = 0;
        try {
            const head = new Uint8Array(await file.slice(0, 4).arrayBuffer());
            if (String.fromCharCode(...head) !== 'PK\x03\x04') {
                toast.error(t.backup.refused.not_zip!);
                return;
            }
            const request = await send(file);
            if (request.status === 202) {
                toast.success(t.backup.uploaded);
                onuploaded();
            } else {
                toast.error(reasonOf(request));
                if (request.status === 401) onloggedout();
            }
        } catch (error) {
            const cancelled = error instanceof DOMException && error.name === 'AbortError';
            if (cancelled) toast.info(t.backup.uploadCancelled);
            else toast.error(t.backup.uploadFailed);
        } finally {
            running = null;
            share = null;
        }
    }

    function chosen() {
        const file = input?.files?.[0];
        if (input) input.value = ''; // the same file can be chosen again
        if (!file || share !== null) return;
        box?.focus({ preventScroll: true }); // the pressed button goes away
        void upload(file);
    }
</script>

<svelte:window
    onbeforeunload={(event) => {
        if (share !== null) event.preventDefault();
    }}
/>

<div
    bind:this={box}
    tabindex="-1"
    role="group"
    aria-label={t.backup.upload}
    class="-mx-3 flex flex-wrap items-center gap-x-6 gap-y-3 rounded-lg px-3 py-4 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
>
    <p class="min-w-56 flex-1 text-sm text-muted-foreground">
        {share === null ? t.backup.uploadHint : t.backup.uploadOpen}
    </p>
    <input
        bind:this={input}
        type="file"
        accept=".zip,application/zip"
        class="hidden"
        aria-label={t.backup.uploadFile}
        onchange={chosen}
    />
    {#if share === null}
        <Button variant="outline" class="h-11 md:h-9" onclick={() => input?.click()}>
            {t.backup.upload}
        </Button>
    {:else}
        <div class="flex w-full items-center gap-3 sm:w-72">
            <div
                class="h-2 flex-1 overflow-hidden rounded-full bg-input"
                role="progressbar"
                aria-label={t.backup.uploading}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(share * 100)}
            >
                <div class="h-full rounded-full bg-primary" style:width={`${share * 100}%`}></div>
            </div>
            <span class="figures text-sm">{percent(share, 1)}</span>
            <Button
                variant="outline"
                class="h-11 md:h-9"
                aria-label={t.backup.uploadCancel}
                onclick={() => running?.abort()}
            >
                {t.backup.cancel}
            </Button>
        </div>
    {/if}
</div>
