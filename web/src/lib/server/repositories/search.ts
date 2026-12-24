import { Database } from 'bun:sqlite';
import type { SearchHit, SnippetPart } from '#lib/types/api.ts';
import type { Catalog } from '../db/catalog.ts';
import { MESSAGE_COLUMNS, toMessageHead, type MessageRow } from '../db/rows.ts';
import type { Clock } from '../time.ts';

// The export parser removes control characters, so these cannot occur in texts.
const ON = '\u0002';
const OFF = '\u0003';
const SNIPPET_CHARS = 180;
const QUERY = /"([^"]+)"|([\p{L}\p{N}\p{M}_]+)/gu;

const fold = (text: string) => text.replaceAll('ё', 'е').replaceAll('Ё', 'Е');

/** FTS5 query: every word must occur, as a beginning of a word; "quotes" match exactly. */
export function searchExpression(text: string): string {
    return [...fold(text.replaceAll('\0', ' ')).matchAll(QUERY)]
        .filter(([match]) => /[\p{L}\p{N}]/u.test(match))
        .map(([, phrase, word]) => (word ? `"${word}"*` : `"${phrase}"`))
        .join(' ');
}

/** Parts of `text` around the first match. `marked` is the folded text with marks. */
export function snippet(text: string, marked: string): SnippetPart[] {
    const spans: [number, number][] = [];
    let position = 0;
    marked
        .replaceAll(OFF, ON)
        .split(ON)
        .forEach((piece, number) => {
            if (number % 2) spans.push([position, position + piece.length]);
            position += piece.length;
        });
    const first = spans[0]?.[0] ?? 0;
    let start = Math.max(0, first - Math.floor(SNIPPET_CHARS / 3));
    if (start) {
        const space = text.indexOf(' ', start);
        if (space >= 0 && space < first) start = space + 1;
    }
    const end = Math.min(text.length, start + SNIPPET_CHARS);
    const parts: SnippetPart[] = start ? [{ text: '…', match: false }] : [];
    let cursor = start;
    for (const [left, right] of spans) {
        if (left >= end) break;
        parts.push({ text: text.slice(cursor, left), match: false });
        parts.push({ text: text.slice(left, Math.min(right, end)), match: true });
        cursor = Math.min(right, end);
    }
    parts.push({ text: text.slice(cursor, end) + (end < text.length ? '…' : ''), match: false });
    return parts.filter((part) => part.text);
}

export class SearchRepository {
    /**
     * Matches are marked in a small index of its own. On the real one, FTS5 would evaluate the
     * whole query again for each text, which takes seconds for a common word.
     */
    readonly #marker = new Database(':memory:');

    constructor(
        private readonly catalog: Catalog,
        private readonly clock: Clock,
    ) {
        this.#marker.run(
            "CREATE VIRTUAL TABLE t USING fts5(text, tokenize='unicode61 remove_diacritics 2')",
        );
    }

    /** Ids of all matching texts, in no useful order. */
    matches(expression: string): number[] {
        return this.catalog.db
            .query<{ rowid: number }, [string]>(
                'SELECT rowid FROM message_fts WHERE message_fts MATCH ?',
            )
            .values(expression)
            .map((row) => row[0] as number);
    }

    /** The texts with these ids, in the same order. */
    hits(ids: number[], expression: string): SearchHit[] {
        type Row = MessageRow & {
            id: number;
            peer_id: number;
            title: string;
            kind: SearchHit['chat']['kind'];
            text: string;
        };
        const rows = new Map(
            this.catalog.db
                .query<Row, [string]>(
                    `SELECT t.id, t.peer_id, c.title, c.kind, t.text, ${MESSAGE_COLUMNS}
                     FROM json_each(?) j CROSS JOIN message_text t ON t.id = j.value
                     JOIN messages m ON m.peer_id = t.peer_id AND m.msg_id = t.msg_id
                     JOIN conversations c ON c.peer_id = t.peer_id`,
                )
                .all(JSON.stringify(ids))
                .map((row) => [row.id, row]),
        );
        const found = ids.flatMap((id) => rows.get(id) ?? []);
        const marked = this.#mark(
            found.map((row) => fold(row.text)),
            expression,
        );
        return found.map((row, i) => ({
            chat: { id: row.peer_id, title: row.title, kind: row.kind },
            message: toMessageHead(row, this.clock),
            snippet: snippet(row.text, marked[i]!),
        }));
    }

    #mark(texts: string[], expression: string): string[] {
        const db = this.#marker;
        const run = db.transaction(() => {
            db.run('DELETE FROM t');
            const insert = db.query('INSERT INTO t(rowid, text) VALUES(?, ?)');
            texts.forEach((text, i) => insert.run(i + 1, text));
            return db
                .query<{ rowid: number; text: string }, [string, string, string]>(
                    'SELECT rowid, highlight(t, 0, ?, ?) AS text FROM t WHERE t MATCH ?',
                )
                .all(ON, OFF, expression);
        });
        const found = new Map(run().map((row) => [row.rowid, row.text]));
        return texts.map((text, i) => found.get(i + 1) ?? text);
    }
}
