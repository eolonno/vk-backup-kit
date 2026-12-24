import type { MediaItem, MediaKind, MediaPage } from '#lib/types/api.ts';
import type { Catalog } from '../db/catalog.ts';
import { KIND_SQL } from '../db/meaning.ts';
import {
    ATTACHMENT_COLUMNS,
    MESSAGE_COLUMNS,
    toAttachment,
    toMessageHead,
    type AttachmentRow,
    type DimensionLookup,
    type MessageRow,
} from '../db/rows.ts';
import { NotFound } from '../errors.ts';
import type { Clock } from '../time.ts';

type Key = [ts: number, seq: number, id: string, ord: number];
type Row = AttachmentRow & MessageRow;

/** A stored file and where its copies are, relative to the backends. */
export interface StoredFile {
    sha256: string;
    size: number;
    ext: string;
    mediaType: string;
    original: string | null;
    enriched: { path: string; sha256: string | null } | null;
}

export type MediaPosition = { at: 'newest' } | { at: 'before' | 'after' | 'around'; id: number };

export class MediaRepository {
    constructor(
        private readonly catalog: Catalog,
        private readonly clock: Clock,
        private readonly dimensions: DimensionLookup,
    ) {}

    /** Stored files of a chat, newest first. `after` means newer than. */
    page(
        chat: number,
        limit: number,
        kinds: readonly MediaKind[],
        position: MediaPosition,
    ): MediaPage {
        if (position.at === 'newest') {
            const rows = this.#rows(chat, kinds, null, '<', limit + 1);
            return this.#result(rows.slice(0, limit), false, rows.length > limit);
        }
        const key = this.#key(chat, position.id);
        if (position.at === 'before') {
            const rows = this.#rows(chat, kinds, key, '<', limit + 1);
            return this.#result(rows.slice(0, limit), true, rows.length > limit);
        }
        if (position.at === 'after') {
            const rows = this.#rows(chat, kinds, key, '>', limit + 1);
            return this.#result(rows.slice(0, limit).reverse(), rows.length > limit, true);
        }
        const half = Math.floor(limit / 2);
        const rest = limit - half; // with the attachment itself
        const newer = this.#rows(chat, kinds, key, '>', half + 1);
        const older = this.#rows(chat, kinds, key, '<=', rest + 1);
        return this.#result(
            [...newer.slice(0, half).reverse(), ...older.slice(0, rest)],
            newer.length > half,
            older.length > rest,
        );
    }

    #key(chat: number, attachment: number): Key {
        const row = this.catalog.db
            .query<{ ts: number; seq: number; msg_id: string; ord: number }, [number, number]>(
                `SELECT m.ts, m.seq, m.msg_id, a.ord FROM attachments a
                 JOIN messages m ON m.peer_id = a.peer_id AND m.msg_id = a.msg_id
                 WHERE a.att_id = ? AND a.peer_id = ?`,
            )
            .get(attachment, chat);
        if (!row) throw new NotFound('no such attachment');
        return [row.ts, row.seq, row.msg_id, row.ord];
    }

    #rows(
        chat: number,
        kinds: readonly MediaKind[],
        key: Key | null,
        compare: '<' | '<=' | '>',
        limit: number,
    ): Row[] {
        const order = compare === '>' ? 'ASC' : 'DESC';
        const where = [...new Set(kinds)].sort().map((kind) => `(${KIND_SQL[kind]})`);
        // The first condition lets SQLite start at the right place of the index.
        const position = key
            ? `AND (m.ts, m.seq, m.msg_id) ${compare[0]}= (?, ?, ?)
               AND (m.ts, m.seq, m.msg_id, a.ord) ${compare} (?, ?, ?, ?)`
            : '';
        // CROSS JOIN fixes the order of the loops: messages first, which are read in order.
        // With a plain JOIN, SQLite may start from all results of the catalog.
        return this.catalog.db
            .query<Row, (string | number)[]>(
                `SELECT ${ATTACHMENT_COLUMNS}, ${MESSAGE_COLUMNS}
                 FROM messages m
                 CROSS JOIN attachments a ON a.peer_id = m.peer_id AND a.msg_id = m.msg_id
                 CROSS JOIN results r ON r.att_id = a.att_id AND r.status = 'verified'
                 CROSS JOIN files f ON f.sha256 = r.sha256
                 WHERE m.peer_id = ? ${position} AND (${where.join(' OR ')})
                 ORDER BY m.ts ${order}, m.seq ${order}, m.msg_id ${order}, a.ord ${order}
                 LIMIT ?`,
            )
            .all(chat, ...(key ? [...key.slice(0, 3), ...key] : []), limit);
    }

    #result(rows: Row[], newer: boolean, older: boolean): MediaPage {
        const items = rows.map((row) => {
            const message = toMessageHead(row, this.clock);
            return { ...toAttachment(row, message.date, this.dimensions), message } as MediaItem;
        });
        return { items, newer, older };
    }

    /**
     * Where a file is. Any backend recorded in the catalog will do: a backup that is mounted
     * elsewhere, for example in a container, has another name but the same relative paths.
     */
    file(sha256: string): StoredFile {
        const row = this.catalog.db
            .query<
                {
                    size: number;
                    ext: string;
                    media_type: string;
                    original: string | null;
                },
                [string]
            >(
                `SELECT size, ext, media_type,
                    (SELECT path FROM stored s WHERE s.sha256 = f.sha256 LIMIT 1) AS original
                 FROM files f WHERE sha256 = ?`,
            )
            .get(sha256);
        if (!row) throw new NotFound('no such file');
        const enriched = this.catalog.db
            .query<{ path: string; content_sha256: string | null }, [string]>(
                `SELECT path, content_sha256 FROM enriched WHERE sha256 = ? ORDER BY path LIMIT 1`,
            )
            .get(sha256);
        return {
            sha256,
            size: row.size,
            ext: row.ext,
            mediaType: row.media_type,
            original: row.original,
            enriched: enriched && { path: enriched.path, sha256: enriched.content_sha256 },
        };
    }
}
