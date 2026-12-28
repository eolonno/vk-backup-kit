<!-- Sends an archive to the worker, which imports it like one from the import folder. -->
<script lang="ts">
    import { onDestroy } from 'svelte';
    import { beforeNavigate } from '$app/navigation';
    import { toast } from 'svelte-sonner';
    import { Button } from '#lib/components/ui/button/index.ts';
    import { percent, t } from '#lib/i18n/index.ts';
    import { link } from '#lib/links.ts';
    import type { ApiError } from '#lib/types/api.ts';

    interface Props {
        onuploaded: () => void;
    }
    let { onuploaded }: Props = $props();

    let input = $state<HTMLInputElement>();
    let box = $state<HTMLElement>();
    let share = $state<number | null>(null);
    /** Everything has left the browser, so cancelling might come too late. */
    let sent = $state(false);
    let running: XMLHttpRequest | null = null;

    let gone = false;
    /** Cancelled, perhaps before there is a request. */
    let stopped = false;

    onDestroy(() => {
        gone = true;
        if (!sent) stop();
    });
    beforeNavigate(({ from, to, willUnload, cancel }) => {
        // The browser itself asks before the site is left, see below.
        if (share === null || sent || willUnload) return;
        if (to?.route.id === from?.route.id) return; // this page stays, and the upload with it
        if (!confirm(t.backup.uploadLeave)) cancel();
    });

    function focusBox() {
        box?.focus({ preventScroll: true });
    }

    function stop() {
        stopped = true;
        running?.abort();
    }

    function cancelUpload() {
        focusBox(); // the pressed button goes away
        stop();
    }

    /** Not `fetch`: only this tells how much has been sent. */
    function send(file: File): Promise<XMLHttpRequest> {
        return new Promise((resolve, reject) => {
            const request = new XMLHttpRequest();
            running = request;
            request.upload.onprogress = ({ loaded }) => (share = Math.min(1, loaded / file.size));
            request.upload.onload = () => {
                if (box?.contains(document.activeElement)) focusBox(); // Cancel goes away
                sent = true;
            };
            request.onload = () => resolve(request);
            request.onerror = () => reject(new Error('network'));
            request.onabort = () => reject(new DOMException('cancelled', 'AbortError'));
            request.open('POST', link('/api/v1/backup/upload'));
            request.setRequestHeader('Content-Type', 'application/zip');
            request.send(file);
        });
    }

    function reasonOf({ status, responseText }: XMLHttpRequest): string {
        try {
            const { error } = JSON.parse(responseText) as ApiError;
            const known = t.backup.refused[error];
            if (known) return known;
        } catch {
            // A proxy in front of the site answers in its own way.
        }
        if (status === 413) return t.backup.refused.too_large!;
        return status < 500 ? t.backup.refusedOther : t.backup.uploadFailed;
    }

    async function upload(file: File) {
        [share, sent, stopped] = [0, false, false];
        try {
            const head = new Uint8Array(await file.slice(0, 4).arrayBuffer());
            if (stopped) throw new DOMException('cancelled', 'AbortError');
            if (String.fromCharCode(...head) !== 'PK\x03\x04') {
                toast.error(t.backup.refused.not_zip!);
                return;
            }
            const request = await send(file);
            if (request.status === 202) {
                toast.success(t.backup.uploaded);
                if (!gone) onuploaded();
            } else {
                toast.error(reasonOf(request));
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
        focusBox(); // the pressed button goes away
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
        {#if share === null}{t.backup.uploadHint}
        {:else}{sent ? t.backup.uploadChecking : t.backup.uploadOpen}{/if}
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
            {#if !sent}
                <Button
                    variant="outline"
                    class="h-11 md:h-9"
                    aria-label={t.backup.uploadCancel}
                    onclick={cancelUpload}
                >
                    {t.backup.cancel}
                </Button>
            {/if}
        </div>
    {/if}
</div>
