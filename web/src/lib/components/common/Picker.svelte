<!-- A button that opens a searchable list. -->
<script lang="ts" generics="T extends { id: number; name: string }">
    import Check from '@lucide/svelte/icons/check';
    import ChevronDown from '@lucide/svelte/icons/chevron-down';
    import { Command, Popover } from 'bits-ui';
    import Avatar from './Avatar.svelte';

    interface Option {
        value: string;
        label: string;
    }
    interface Props {
        label: string;
        placeholder: string;
        none: string;
        /** Text on the button. */
        current: string;
        value: string;
        /** Always on top of the list, such as "anyone". */
        fixed: Option[];
        find: (text: string, signal: AbortSignal) => T[] | Promise<T[]>;
        onchoose: (value: string) => void;
        /** The list was closed, but its button is off and cannot take the focus. */
        onlost?: () => void;
    }
    let { label, placeholder, none, current, value, fixed, find, onchoose, onlost }: Props =
        $props();

    let open = $state(false);
    let trigger = $state<HTMLElement | null>(null);
    let content = $state<HTMLElement | null>(null);
    let text = $state('');
    /** The field that was clicked while the list was open. */
    let clicked: HTMLElement | null = null;
    let found = $state.raw<T[]>([]);

    $effect(() => {
        if (!open) return;
        clicked = null;
        const abort = new AbortController();
        const wanted = text;
        const timer = setTimeout(async () => {
            try {
                const result = await find(wanted, abort.signal);
                if (!abort.signal.aborted) found = result;
            } catch {
                if (!abort.signal.aborted) found = [];
            }
        }, 80);
        return () => {
            clearTimeout(timer);
            abort.abort();
        };
    });

    const fieldOf = (target: EventTarget | null) =>
        target instanceof Element ? target.closest<HTMLElement>('input, select, textarea') : null;

    /**
     * The list closes a moment after a click, and holds the focus until then, so the first letters
     * would be lost. A touch can be the start of scrolling and is left to the list.
     */
    function leave({ target, pointerType }: PointerEvent) {
        if (!open || pointerType === 'touch') return;
        const field = fieldOf(target);
        if (!field || content?.contains(field)) return;
        clicked = field;
        open = false;
    }

    function choose(next: string) {
        open = false;
        text = '';
        onchoose(next);
    }

    const ITEM =
        'flex min-h-10 cursor-pointer items-center gap-2.5 rounded-md px-2 text-sm data-selected:bg-accent';
</script>

<svelte:window onpointerdowncapture={leave} />

<Popover.Root bind:open>
    <Popover.Trigger
        bind:ref={trigger}
        aria-label="{label}: {current}"
        class={[
            'flex h-11 max-w-60 items-center gap-1.5 rounded-lg border border-input bg-background px-3 text-sm md:h-9',
            value && 'border-primary text-primary',
        ]}
    >
        <span class="text-muted-foreground">{label}</span>
        <span class="truncate">{current}</span>
        <ChevronDown class="size-4 shrink-0 text-muted-foreground" />
    </Popover.Trigger>
    <Popover.Portal>
        <Popover.Content
            bind:ref={content}
            align="start"
            sideOffset={4}
            collisionPadding={8}
            onInteractOutside={({ target }) => (clicked = fieldOf(target))}
            onCloseAutoFocus={(event) => {
                if (clicked) {
                    event.preventDefault();
                    clicked.focus();
                    clicked = null;
                    return;
                }
                if (!trigger?.matches(':disabled')) return;
                event.preventDefault();
                onlost?.();
            }}
            class="z-40 w-76 overflow-hidden rounded-lg border bg-popover shadow-lg"
        >
            <Command.Root shouldFilter={false} {label}>
                <Command.Input
                    bind:value={text}
                    {placeholder}
                    class="h-11 w-full border-b bg-transparent px-3 text-sm outline-none placeholder:text-muted-foreground"
                />
                <Command.List class="max-h-72 scrollbar-slim overflow-y-auto p-1">
                    {#if !text}
                        {#each fixed as option (option.value)}
                            <Command.Item
                                value="fixed-{option.value}"
                                onSelect={() => choose(option.value)}
                                class={ITEM}
                            >
                                {option.label}
                                {#if option.value === value}<Check class="ml-auto size-4" />{/if}
                            </Command.Item>
                        {/each}
                    {/if}
                    {#each found as option (option.id)}
                        <Command.Item
                            value={String(option.id)}
                            onSelect={() => choose(String(option.id))}
                            class={ITEM}
                        >
                            <Avatar
                                id={option.id}
                                name={option.name}
                                class="size-6 text-[0.5625rem]"
                            />
                            <span class="truncate">{option.name}</span>
                            {#if String(option.id) === value}
                                <Check class="ml-auto size-4 shrink-0" />
                            {/if}
                        </Command.Item>
                    {:else}
                        {#if text}<p class="px-2 py-3 text-sm text-muted-foreground">{none}</p>{/if}
                    {/each}
                </Command.List>
            </Command.Root>
        </Popover.Content>
    </Popover.Portal>
</Popover.Root>
