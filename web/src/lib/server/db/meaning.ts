import type { MediaKind, Reason, Status } from '#lib/types/api.ts';

const VIDEO_EXTS = new Set(['mp4', 'mov', 'm4v', 'webm', 'mkv']);

export function mediaKind(ext: string, mediaType: string): MediaKind {
    if (mediaType.startsWith('image/')) return 'photo';
    if (mediaType.startsWith('video/') || VIDEO_EXTS.has(ext)) return 'video';
    if (mediaType.startsWith('audio/')) return 'audio';
    return 'other';
}

/** The same rule as `mediaKind`, for WHERE clauses. */
export const KIND_SQL: Record<MediaKind, string> = {
    photo: "f.media_type LIKE 'image/%'",
    video: `(f.media_type LIKE 'video/%' OR (f.media_type NOT LIKE 'image/%'
        AND f.ext IN (${[...VIDEO_EXTS].map((ext) => `'${ext}'`).join(', ')})))`,
    audio: "f.media_type LIKE 'audio/%'",
    other: `f.media_type NOT LIKE 'image/%' AND f.media_type NOT LIKE 'video/%'
        AND f.media_type NOT LIKE 'audio/%'
        AND f.ext NOT IN (${[...VIDEO_EXTS].map((ext) => `'${ext}'`).join(', ')})`,
};

const DENIED: readonly (readonly [string, Reason])[] = [
    ['album denied', 'private_album'],
    ['deleted', 'deleted'],
    ['removed', 'deleted'],
    ['private profile', 'private_profile'],
    ['denied', 'denied'],
];

/** Why there is no file. */
export function reasonFor(
    status: Status | null,
    detail: string,
    httpStatus: number | null,
): Reason {
    switch (status) {
        case null:
        case 'pending':
            return 'pending';
        case 'verified':
            return 'no_details';
        case 'placeholder':
            return 'not_in_export';
        case 'excluded':
            return detail.toLowerCase().startsWith('removed') ? 'removed_from_backup' : 'too_large';
        case 'not_found_or_denied': {
            const text = detail.toLowerCase();
            const known = DENIED.find(([part]) => text.includes(part));
            if (known) return known[1];
            return httpStatus === 404 || httpStatus === 410 ? 'deleted' : 'gone_or_denied';
        }
        default:
            return status;
    }
}

/** A link worth showing: pages, not signed file links, and only http(s). */
export function pageLink(url: string | null, urlKind: string, detail: string): string | null {
    const youtube = /^youtube:([\w-]{11})$/.exec(detail);
    if (youtube) return `https://www.youtube.com/watch?v=${youtube[1]}`;
    if (!url || urlKind === 'direct') return null;
    const parsed = URL.parse(url);
    return parsed && /^https?:$/.test(parsed.protocol) && parsed.hostname ? url : null;
}
