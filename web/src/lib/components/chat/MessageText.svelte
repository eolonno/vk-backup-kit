<!-- User content: always text nodes, never HTML. -->
<script lang="ts">
    import { tokenize } from '#lib/utils/text.ts';

    let { text }: { text: string } = $props();
</script>

<!-- prettier-ignore -->
<p class="wrap-anywhere whitespace-pre-wrap">{#each tokenize(text) as token, i (i)}{#if token.type === 'text'}{token.text}{:else}<a
    href={token.href}
    target="_blank"
    rel="noopener noreferrer external"
    class="font-medium text-primary underline decoration-primary/35 underline-offset-2 hover:decoration-primary dark:text-inherit">{token.text}</a>{/if}{/each}</p>
