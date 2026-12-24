import type { Database } from 'bun:sqlite';
import type { Category, ChatKind, ChatPreview, MediaKind, Reason, Status } from '#lib/types/api.ts';
import { isNotice, plainText } from '#lib/utils/text.ts';
import type { Catalog } from '../db/catalog.ts';
import { mediaKind, reasonFor } from '../db/meaning.ts';
import { log } from '../log/index.ts';
import type { Clock } from '../time.ts';

export interface Sender {
    id: number | null;
    name: string;
    own: boolean;
    messages: number;
}

export interface MediaCount {
    category: Category;
    status: Status;
    reason: Reason | null;
    count: number;
}

export interface FileCount {
    kind: MediaKind;
    files: number;
    bytes: number;
}

/** What the statistics need to know about one chat. */
export interface ChatFacts {
    index: number;
    id: number;
    title: string;
    kind: ChatKind;
    messages: number;
    own: number;
    firstTs: number;
    lastTs: number;
    /** Local day number -> [all, own]. In order of time. */
    days: Map<number, [number, number]>;
    /** Messages per weekday (0 is Monday) and hour: `weekday * 24 + hour`. */
    rhythm: Uint32Array;
    senders: Map<number | null, Sender>;
    media: Map<string, MediaCount>;
    files: Map<MediaKind, FileCount>;
    stored: number;
    preview: ChatPreview | null;
}

/** Position, chat and sender of every text by its id, so that search can filter and sort. */
export interface TextIndex {
    ts: Uint32Array;
    chat: Int32Array;
    sender: Float64Array;
    own: Uint8Array;
}

export interface Snapshot {
    stamp: string;
    /** Changes when the catalog is replaced by another file, not when it is written to. */
    file: string;
    builtMs: number;
    chats: ChatFacts[];
    byId: Map<number, ChatFacts>;
    texts: TextIndex;
    hasText: boolean;
    /** Unique stored files of the whole archive. */
    files: FileCount[];
    /** Results derived from this snapshot. */
    memo: Map<string, unknown>;
}

const SLICE_MS = 12;

/** Lets other requests run in between, because SQLite calls block the event loop. */
async function eachRow<T>(rows: Iterable<T>, visit: (row: T) => void): Promise<void> {
    let started = performance.now();
    let count = 0;
    for (const row of rows) {
        visit(row);
        if (++count % 256 === 0 && performance.now() - started > SLICE_MS) {
            await new Promise((resolve) => setImmediate(resolve));
            started = performance.now();
        }
    }
}

function addFile(target: Map<MediaKind, FileCount>, kind: MediaKind, bytes: number): void {
    const entry = target.get(kind);
    if (entry) {
        entry.files++;
        entry.bytes += bytes;
    } else target.set(kind, { kind, files: 1, bytes });
}

async function build(db: Database, clock: Clock, stamp: string, file: string): Promise<Snapshot> {
    const started = performance.now();
    const chats = db
        .query<{ peer_id: number; kind: ChatKind; title: string }, []>(
            'SELECT peer_id, kind, title FROM conversations ORDER BY peer_id',
        )
        .all()
        .map((row, index): ChatFacts => ({
            index,
            id: row.peer_id,
            title: row.title.trim() || `#${row.peer_id}`,
            kind: row.kind,
            messages: 0,
            own: 0,
            firstTs: 0,
            lastTs: 0,
            days: new Map(),
            rhythm: new Uint32Array(168),
            senders: new Map(),
            media: new Map(),
            files: new Map(),
            stored: 0,
            preview: null,
        }));
    const byId = new Map(chats.map((chat) => [chat.id, chat]));

    const size =
        (db.query<{ n: number | null }, []>('SELECT MAX(id) AS n FROM message_text').get()?.n ??
            0) + 1;
    const texts: TextIndex = {
        ts: new Uint32Array(size),
        chat: new Int32Array(size).fill(-1),
        sender: new Float64Array(size),
        own: new Uint8Array(size),
    };
    type MessageFacts = {
        ts: number;
        sender_id: number | null;
        sender_name: string | null;
        is_self: number;
        text_id: number | null;
    };
    const messages = db.query<MessageFacts, [number]>(
        `SELECT m.ts, m.sender_id, m.sender_name, m.is_self, t.id AS text_id FROM messages m
         LEFT JOIN message_text t ON t.peer_id = m.peer_id AND t.msg_id = m.msg_id
         WHERE m.peer_id = ? ORDER BY m.ts, m.seq, m.msg_id`,
    );
    for (const chat of chats) {
        await eachRow(messages.iterate(chat.id), (row) => {
            const own = row.is_self === 1;
            chat.messages++;
            if (own) chat.own++;
            const sender = chat.senders.get(row.sender_id);
            if (sender) {
                sender.messages++;
                sender.name = row.sender_name ?? sender.name; // people rename themselves
            } else {
                const name = row.sender_name ?? '';
                chat.senders.set(row.sender_id, { id: row.sender_id, name, own, messages: 1 });
            }
            if (row.text_id !== null) {
                texts.ts[row.text_id] = row.ts;
                texts.chat[row.text_id] = chat.index;
                texts.sender[row.text_id] = row.sender_id ?? 0;
                texts.own[row.text_id] = row.is_self;
            }
            if (!row.ts) return;
            chat.firstTs ||= row.ts;
            chat.lastTs = row.ts;
            const { day, hour, weekday } = clock.parts(row.ts);
            chat.rhythm[weekday * 24 + hour]!++;
            const counts = chat.days.get(day);
            if (counts) {
                counts[0]++;
                counts[1] += row.is_self;
            } else chat.days.set(day, [1, row.is_self]);
        });
        chat.preview = preview(db, chat);
    }

    type MediaFacts = {
        peer_id: number;
        category: Category;
        status: Status | null;
        detail: string | null;
        http_status: number | null;
        sha256: string | null;
        size: number;
        ext: string;
        media_type: string;
    };
    const seen = new Set<string>();
    const seenInChat = new Set<string>();
    const files = new Map<MediaKind, FileCount>();
    let current = NaN;
    await eachRow(
        db
            .query<MediaFacts, []>(
                `SELECT a.peer_id, a.category, r.status, r.detail, r.http_status,
                    f.sha256, f.size, f.ext, f.media_type
                 FROM attachments a INDEXED BY sqlite_autoindex_attachments_1
                 LEFT JOIN results r ON r.att_id = a.att_id
                 LEFT JOIN files f ON f.sha256 = r.sha256 AND r.status = 'verified'
                 ORDER BY a.peer_id`,
            )
            .iterate(),
        (row) => {
            const chat = byId.get(row.peer_id);
            if (!chat) return;
            if (current !== row.peer_id) seenInChat.clear();
            current = row.peer_id;
            const status = row.status ?? 'pending';
            const reason = row.sha256
                ? null
                : reasonFor(row.status, row.detail ?? '', row.http_status);
            const key = `${row.category}|${status}|${reason}`;
            const entry = chat.media.get(key);
            if (entry) entry.count++;
            else chat.media.set(key, { category: row.category, status, reason, count: 1 });
            if (!row.sha256) return;
            chat.stored++;
            const kind = mediaKind(row.ext, row.media_type);
            if (!seenInChat.has(row.sha256)) {
                seenInChat.add(row.sha256);
                addFile(chat.files, kind, row.size);
            }
            if (!seen.has(row.sha256)) {
                seen.add(row.sha256);
                addFile(files, kind, row.size);
            }
        },
    );
    return {
        stamp,
        file,
        builtMs: Math.round(performance.now() - started),
        chats,
        byId,
        texts,
        hasText: size > 1,
        files: [...files.values()],
        memo: new Map(),
    };
}

function preview(db: Database, chat: ChatFacts): ChatPreview | null {
    const row = db
        .query<
            {
                sender_name: string | null;
                is_self: number;
                text: string | null;
                category: Category | null;
            },
            [number]
        >(
            `SELECT m.sender_name, m.is_self,
                (SELECT substr(t.text, 1, 160) FROM message_text t
                 WHERE t.peer_id = m.peer_id AND t.msg_id = m.msg_id) AS text,
                (SELECT a.category FROM attachments a
                 WHERE a.peer_id = m.peer_id AND a.msg_id = m.msg_id
                 ORDER BY a.ord LIMIT 1) AS category
             FROM messages m WHERE m.peer_id = ?
             ORDER BY m.ts DESC, m.seq DESC, m.msg_id DESC LIMIT 1`,
        )
        .get(chat.id);
    if (!row) return null;
    return {
        notice: chat.kind === 'group' && isNotice(row.sender_name, row.text ?? ''),
        text: plainText(row.text ?? '').slice(0, 100),
        own: row.is_self === 1,
        sender: chat.kind === 'group' && !row.is_self ? row.sender_name : null,
        category: row.category,
    };
}

/**
 * Aggregates over the whole catalog, computed once per version of the file.
 *
 * One pass over everything takes a few seconds, while the result fits in some 50 MB for a million
 * messages. Afterwards the chat list, statistics and the order of search results need no
 * large queries. While `vkbackup fetch` is writing, the numbers may be a minute old.
 */
export class SnapshotRepository {
    #current: Snapshot | null = null;
    #checked = 0;
    #building: Promise<Snapshot> | null = null;

    constructor(
        private readonly catalog: Catalog,
        private readonly clock: Clock,
        private readonly refreshMs = 60_000,
    ) {}

    async get(): Promise<Snapshot> {
        const current = this.#current;
        if (!current) return this.#rebuild();
        if (Date.now() - this.#checked > this.refreshMs) {
            this.#checked = Date.now();
            if (this.catalog.stamp() !== current.stamp)
                this.#rebuild().catch((error) => log.error('cannot refresh statistics', { error }));
        }
        return current;
    }

    /** For work with ids of the catalog: another file may have given them to other messages. */
    async forThisFile(): Promise<Snapshot> {
        const snapshot = await this.get();
        if (snapshot.file === this.catalog.file()) return snapshot;
        await this.#building; // may have started with the old file
        const next = this.#current;
        return next && next.file === this.catalog.file() ? next : this.#rebuild();
    }

    #rebuild(): Promise<Snapshot> {
        this.#building ??= (async () => {
            const stamp = this.catalog.stamp();
            const file = this.catalog.file();
            const db = this.catalog.fork();
            try {
                this.#current = await build(db, this.clock, stamp, file);
                this.#checked = Date.now();
                log.info('catalog read', {
                    ms: this.#current.builtMs,
                    chats: this.#current.chats.length,
                });
                return this.#current;
            } finally {
                db.close();
                this.#building = null;
            }
        })();
        return this.#building;
    }
}

/** A result that depends on nothing but the snapshot. */
export function memo<T>(snapshot: Snapshot, key: string, compute: () => T): T {
    if (!snapshot.memo.has(key)) snapshot.memo.set(key, compute());
    return snapshot.memo.get(key) as T;
}
