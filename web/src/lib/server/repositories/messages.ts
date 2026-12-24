import type { Message, MessagePage } from '#lib/types/api.ts';
import type { Catalog } from '../db/catalog.ts';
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

type Key = [ts: number, seq: number, id: string];

export type Position =
    | { at: 'end' }
    | { at: 'before' | 'after' | 'around'; id: string }
    | { at: 'date'; date: string };

const PAGE = `SELECT ${MESSAGE_COLUMNS} FROM messages m WHERE m.peer_id = ?`;
const NEWEST_FIRST = 'ORDER BY m.ts DESC, m.seq DESC, m.msg_id DESC LIMIT ?';
const OLDEST_FIRST = 'ORDER BY m.ts, m.seq, m.msg_id LIMIT ?';

/** Lists are paged by key, which stays fast at any depth of a chat. */
export class MessageRepository {
    constructor(
        private readonly catalog: Catalog,
        private readonly clock: Clock,
        private readonly dimensions: DimensionLookup,
    ) {}

    /** One page in chronological order. */
    page(chat: number, limit: number, position: Position): MessagePage {
        switch (position.at) {
            case 'end': {
                const rows = this.#end(chat, limit + 1);
                return this.#result(
                    chat,
                    rows.slice(0, limit).reverse(),
                    rows.length > limit,
                    false,
                );
            }
            case 'before': {
                const rows = this.#older(chat, this.#key(chat, position.id), limit + 1);
                return this.#result(
                    chat,
                    rows.slice(0, limit).reverse(),
                    rows.length > limit,
                    true,
                );
            }
            case 'after': {
                const rows = this.#newer(chat, this.#key(chat, position.id), limit + 1, false);
                return this.#result(chat, rows.slice(0, limit), true, rows.length > limit);
            }
            case 'around':
                return this.#around(chat, limit, this.#key(chat, position.id));
            case 'date':
                return this.#around(chat, limit, [this.clock.startOf(position.date), -1, '']);
        }
    }

    #around(chat: number, limit: number, key: Key): MessagePage {
        const head = Math.max(1, Math.floor(limit / 2));
        const past = this.#older(chat, key, head + 1);
        const future = this.#newer(chat, key, limit - head + 1, true);
        const rows = [...past.slice(0, head).reverse(), ...future.slice(0, limit - head)];
        const page = this.#result(chat, rows, past.length > head, future.length > limit - head);
        // Past the last message, the last one is the closest.
        return { ...page, target: (future[0] ?? past[0])?.msg_id ?? null };
    }

    #key(chat: number, id: string): Key {
        const row = this.catalog.db
            .query<Pick<MessageRow, 'ts' | 'msg_id'> & { seq: number }, [number, string]>(
                'SELECT ts, seq, msg_id FROM messages WHERE peer_id = ? AND msg_id = ?',
            )
            .get(chat, id);
        if (!row) throw new NotFound('no such message');
        return [row.ts, row.seq, row.msg_id];
    }

    #end(chat: number, limit: number): MessageRow[] {
        return this.catalog.db
            .query<MessageRow, [number, number]>(`${PAGE} ${NEWEST_FIRST}`)
            .all(chat, limit);
    }

    #older(chat: number, key: Key, limit: number): MessageRow[] {
        return this.catalog.db
            .query<MessageRow, [number, ...Key, number]>(
                `${PAGE} AND (m.ts, m.seq, m.msg_id) < (?, ?, ?) ${NEWEST_FIRST}`,
            )
            .all(chat, ...key, limit);
    }

    #newer(chat: number, key: Key, limit: number, inclusive: boolean): MessageRow[] {
        return this.catalog.db
            .query<MessageRow, [number, ...Key, number]>(
                `${PAGE} AND (m.ts, m.seq, m.msg_id) ${inclusive ? '>=' : '>'} (?, ?, ?)
                 ${OLDEST_FIRST}`,
            )
            .all(chat, ...key, limit);
    }

    #result(chat: number, rows: MessageRow[], older: boolean, newer: boolean): MessagePage {
        const ids = JSON.stringify(rows.map((row) => row.msg_id));
        const texts = new Map(
            this.catalog.db
                .query<{ msg_id: string; text: string }, [number, string]>(
                    `SELECT msg_id, text FROM message_text
                     WHERE peer_id = ? AND msg_id IN (SELECT value FROM json_each(?))`,
                )
                .all(chat, ids)
                .map((row) => [row.msg_id, row.text]),
        );
        const attachments = new Map<string, AttachmentRow[]>();
        for (const row of this.catalog.db
            .query<AttachmentRow, [number, string]>(
                `SELECT ${ATTACHMENT_COLUMNS} FROM attachments a
                 LEFT JOIN results r ON r.att_id = a.att_id
                 LEFT JOIN files f ON f.sha256 = r.sha256 AND r.status = 'verified'
                 WHERE a.peer_id = ? AND a.msg_id IN (SELECT value FROM json_each(?))
                 ORDER BY a.msg_id, a.ord`,
            )
            .iterate(chat, ids)) {
            const list = attachments.get(row.msg_id);
            if (list) list.push(row);
            else attachments.set(row.msg_id, [row]);
        }
        const messages = rows.map((row): Message => {
            const head = toMessageHead(row, this.clock);
            return {
                ...head,
                text: texts.get(row.msg_id) ?? '',
                attachments: (attachments.get(row.msg_id) ?? []).map((a) =>
                    toAttachment(a, head.date, this.dimensions),
                ),
            };
        });
        return { messages, older, newer, target: null };
    }
}
