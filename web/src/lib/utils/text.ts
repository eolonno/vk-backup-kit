export type TextToken =
    { type: 'text'; text: string } | { type: 'link' | 'mention'; text: string; href: string };

// Web links, and VK mentions such as [id1|Anna].
const TOKEN =
    /(?<url>https?:\/\/[^\s<>"]*[^\s<>".,;:!?'»)\]])|\[(?<page>(?:id|club|public|event)\d{1,12})\|(?<name>[^\]\n]{1,200})\]/g;

/** Splits a message into parts for the page. Nothing here is ever treated as HTML. */
export function tokenize(text: string): TextToken[] {
    const tokens: TextToken[] = [];
    let end = 0;
    for (const match of text.matchAll(TOKEN)) {
        const { url, page, name } = match.groups!;
        const href = url ? URL.parse(url)?.href : `https://vk.com/${page}`;
        if (!href) continue;
        if (match.index > end) tokens.push({ type: 'text', text: text.slice(end, match.index) });
        tokens.push(
            url ? { type: 'link', text: url, href } : { type: 'mention', text: name!, href },
        );
        end = match.index + match[0].length;
    }
    if (end < text.length) tokens.push({ type: 'text', text: text.slice(end) });
    return tokens;
}

/** Notices such as "Anna Example left the chat": the export writes them like any message. */
export function isNotice(sender: string | null, text: string): boolean {
    return !!sender && sender.includes(' ') && text.startsWith(`${sender} `);
}

/** One line without mention markup. */
export function plainText(text: string): string {
    return text
        .replace(/\[(?:id|club|public|event)\d{1,12}\|([^\]\n]{1,200})\]/g, '$1')
        .replace(/\s+/g, ' ')
        .trim();
}
