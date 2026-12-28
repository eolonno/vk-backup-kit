import { t } from './i18n/index.ts';
import { link } from './links.ts';
import type {
    Attachment,
    MediaKind,
    MediaPage,
    MessagePage,
    Participant,
    SearchPage,
} from './types/api.ts';

type Params = Record<string, string | number | null | undefined>;

export function query(params: Params): string {
    const search = new URLSearchParams();
    for (const [name, value] of Object.entries(params))
        if (value !== undefined && value !== null && value !== '') search.set(name, String(value));
    const text = search.toString();
    return text && `?${text}`;
}

async function get<T>(path: string, params: Params, signal?: AbortSignal): Promise<T> {
    let response: Response;
    try {
        response = await fetch(link(`/api/v1/${path}${query(params)}`), { signal });
    } catch (error) {
        if (signal?.aborted) throw error;
        throw new Error(t.errors.network, { cause: error });
    }
    if (response.ok) return (await response.json()) as T;
    // The answer itself is in English, for programs.
    if (response.status === 404) throw new Error(t.errors.notFoundHint);
    throw new Error(response.status === 503 ? t.errors.catalog : t.errors.server);
}

export type Cursor = { before?: string; after?: string; around?: string };

export const api = {
    messages: (chat: number, cursor: Cursor, signal?: AbortSignal) =>
        get<MessagePage>(`chats/${chat}/messages`, cursor, signal),
    media: (
        chat: number,
        kinds: readonly MediaKind[],
        cursor: { before?: number; after?: number; around?: number },
        signal?: AbortSignal,
    ) => get<MediaPage>(`chats/${chat}/media`, { kind: kinds.join(','), ...cursor }, signal),
    search: (filter: Params, signal?: AbortSignal) => get<SearchPage>('search', filter, signal),
    people: async (q: string, chat: number | undefined, signal?: AbortSignal) =>
        (await get<{ people: Participant[] }>('people', { q, chat }, signal)).people,
};

export const mediaUrl = (sha256: string) => link(`/api/v1/media/${sha256}`);
export const downloadUrl = (sha256: string) => link(`/api/v1/media/${sha256}?download`);
export const thumbUrl = (sha256: string, size: 320 | 640) =>
    link(`/api/v1/thumbs/${sha256}?size=${size}`);

export const messageHref = (chat: number, message: string) =>
    link(`/chats/${chat}?m=${encodeURIComponent(message)}`);

/** Photos and videos open in the media viewer. */
export const isViewable = (attachment: Attachment) =>
    attachment.file?.kind === 'photo' || attachment.file?.kind === 'video';
