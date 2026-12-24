import type { Range } from '../storage/index.ts';

export const IMMUTABLE = 'private, max-age=31536000, immutable';
export const FILE_CSP = "default-src 'none'; sandbox";

/** What a browser may show by itself. Everything else (HTML, SVG, ...) could run scripts. */
const INLINE = /^(?:image\/(?!svg)|audio\/|video\/)[a-z0-9.+-]+$/;
const TYPE = /^[a-z0-9.+-]+\/[a-z0-9.+-]+$/;

/** Several ranges at once and malformed headers are ignored, as the HTTP standard allows. */
export function parseRange(header: string | null, size: number): Range | 'invalid' | null {
    const match = /^bytes=(\d*)-(\d*)$/.exec((header ?? '').replaceAll(' ', ''));
    if (!match || (!match[1] && !match[2])) return null;
    if (!match[1]) {
        const length = Math.min(Number(match[2]), size);
        return length ? { start: size - length, length } : 'invalid';
    }
    const start = Number(match[1]);
    if (match[2] && Number(match[2]) < start) return null;
    if (start >= size) return 'invalid';
    const end = match[2] ? Math.min(Number(match[2]), size - 1) : size - 1;
    return { start, length: end - start + 1 };
}

export function contentType(mediaType: string, ext: string): { type: string; inline: boolean } {
    let type = mediaType.split(';')[0]!.trim().toLowerCase();
    if (!TYPE.test(type) || type === 'application/octet-stream')
        type = Bun.file(`x.${ext}`).type.split(';')[0]!;
    if (INLINE.test(type)) return { type, inline: true };
    return {
        type: type === 'application/pdf' ? type : 'application/octet-stream',
        inline: false,
    };
}

export function etagMatches(header: string | null, etag: string): boolean {
    return (header ?? '').split(',').some((tag) => tag.trim().replace(/^W\//, '') === etag);
}
