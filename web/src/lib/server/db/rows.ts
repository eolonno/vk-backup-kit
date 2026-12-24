import type { Attachment, Category, MediaFile, MessageHead, Status } from '#lib/types/api.ts';
import type { Clock } from '../time.ts';
import { mediaKind, pageLink, reasonFor } from './meaning.ts';

export interface MessageRow {
    msg_id: string;
    sender_id: number | null;
    sender_name: string | null;
    is_self: number;
    ts: number;
    ts_text: string | null;
}

export interface AttachmentRow {
    att_id: number;
    msg_id: string;
    type: string;
    category: Category;
    url: string | null;
    url_kind: string;
    status: Status | null;
    detail: string | null;
    http_status: number | null;
    sha256: string | null;
    size: number | null;
    ext: string | null;
    media_type: string | null;
}

export const MESSAGE_COLUMNS = 'm.msg_id, m.sender_id, m.sender_name, m.is_self, m.ts, m.ts_text';
export const ATTACHMENT_COLUMNS = `a.att_id, a.msg_id, a.type, a.category, a.url, a.url_kind,
    r.status, r.detail, r.http_status, f.sha256, f.size, f.ext, f.media_type`;

export interface Dimensions {
    width: number;
    height: number;
}
/** Sizes of pictures as the thumbnail cache has seen them. */
export type DimensionLookup = (sha256: string) => Dimensions | null;

export function toMessageHead(row: MessageRow, clock: Clock): MessageHead {
    return {
        id: row.msg_id,
        senderId: row.sender_id,
        sender: row.sender_name,
        own: row.is_self === 1,
        ts: row.ts,
        date: row.ts ? clock.date(row.ts) : null,
        time: row.ts ? clock.time(row.ts) : (row.ts_text ?? ''),
    };
}

export function toAttachment(
    row: AttachmentRow,
    date: string | null,
    dimensions: DimensionLookup,
): Attachment {
    const file = toFile(row, date, dimensions);
    return {
        id: row.att_id,
        type: row.type,
        category: row.category,
        status: row.status ?? 'pending',
        link: pageLink(row.url, row.url_kind, row.detail ?? ''),
        file,
        reason: file ? null : reasonFor(row.status, row.detail ?? '', row.http_status),
    };
}

function toFile(
    row: AttachmentRow,
    date: string | null,
    dimensions: DimensionLookup,
): MediaFile | null {
    if (row.sha256 === null) return null;
    const ext = row.ext ?? 'bin';
    const kind = mediaKind(ext, row.media_type ?? '');
    const size = kind === 'photo' ? (dimensions(row.sha256) ?? sizeInLink(row.url)) : null;
    return {
        sha256: row.sha256,
        kind,
        size: row.size ?? 0,
        ext,
        name: `${[row.category, date, row.sha256.slice(0, 8)].filter(Boolean).join('_')}.${ext}`,
        width: size?.width ?? null,
        height: size?.height ?? null,
    };
}

/** VK's links to photos say how large the picture is: `...jpg?size=1280x960&...`. */
export function sizeInLink(url: string | null): Dimensions | null {
    const match = url && /[?&]size=(\d{1,5})x(\d{1,5})(?:&|$)/.exec(url);
    if (!match) return null;
    const [width, height] = [Number(match[1]), Number(match[2])];
    return width && height ? { width, height } : null;
}
