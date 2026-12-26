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
    /** Unix times of the dated messages; 0 if there are none. */
    firstTs: number;
    lastTs: number;
}

/** What the archive says about a person outside of the chats, such as a friend or a gift. */
export interface PersonEntry {
    section: string;
    person: number;
    name: string;
    /** Null if the texts were left out of the catalog. */
    text: string | null;
    ts: number;
    /** Whether the newest archive still has it. */
    current: boolean;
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
    /** By id. Without one, others are known only by their name, and the owner has the key null. */
    senders: Map<number | string | null, Sender>;
    media: Map<string, MediaCount>;
    files: Map<MediaKind, FileCount>;
    stored: number;
    preview: ChatPreview | null;
}

export interface Snapshot {
    stamp: string;
    builtMs: number;
    chats: ChatFacts[];
    byId: Map<number, ChatFacts>;
    hasText: boolean;
    /** VK id of the owner of the archive, if the catalog has it. */
    owner: number | null;
    /** In the order of the archive. */
    entries: PersonEntry[];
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

async function build(db: Database, clock: Clock, stamp: string): Promise<Snapshot> {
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

    const hasText = !!db.query('SELECT 1 FROM message_text LIMIT 1').get();
    type MessageFacts = {
        ts: number;
        sender_id: number | null;
        sender_name: string | null;
        is_self: number;
    };
    const messages = db.query<MessageFacts, [number]>(
        `SELECT m.ts, m.sender_id, m.sender_name, m.is_self FROM messages m
         WHERE m.peer_id = ? ORDER BY m.ts, m.seq, m.msg_id`,
    );
    for (const chat of chats) {
        await eachRow(messages.iterate(chat.id), (row) => {
            const own = row.is_self === 1;
            chat.messages++;
            if (own) chat.own++;
            const key = row.sender_id ?? (own ? null : (row.sender_name ?? ''));
            const sender = chat.senders.get(key);
            if (sender) {
                sender.messages++;
                sender.name = row.sender_name ?? sender.name; // people rename themselves
            } else {
                const name = row.sender_name ?? '';
                chat.senders.set(key, {
                    id: row.sender_id,
                    name,
                    own,
                    messages: 1,
                    firstTs: 0,
                    lastTs: 0,
                });
            }
            if (!row.ts) return;
            const dated = chat.senders.get(key)!;
            dated.firstTs ||= row.ts;
            dated.lastTs = row.ts;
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
    const owner = db
        .query<{ value: string }, []>("SELECT value FROM meta WHERE key = 'owner_id'")
        .get();
    const entries = db
        .query<Omit<PersonEntry, 'current'> & { current: number }, []>(
            `SELECT section, person_id AS person, title AS name, text, ts, current FROM entries
             WHERE person_id IS NOT NULL AND NOT hidden ORDER BY section, position, id`,
        )
        .all()
        .map((row) => ({ ...row, current: row.current === 1 }));
    return {
        stamp,
        builtMs: Math.round(performance.now() - started),
        chats,
        byId,
        hasText,
        owner: Number(owner?.value) || null,
        entries,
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
 * messages. Afterwards the chat list and statistics need no large queries. While `vkbackup fetch` is writing, the numbers may be a minute old.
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

    #rebuild(): Promise<Snapshot> {
        // `finally` runs later even if reading fails at once, so a failure is never kept.
        this.#building ??= this.#read().finally(() => (this.#building = null));
        return this.#building;
    }

    async #read(): Promise<Snapshot> {
        const stamp = this.catalog.stamp();
        const db = this.catalog.fork();
        try {
            const next = await build(db, this.clock, stamp);
            this.#current = next;
            this.#checked = Date.now();
            log.info('catalog read', { ms: next.builtMs, chats: next.chats.length });
            return next;
        } finally {
            db.close();
        }
    }
}

/** A result that depends on nothing but the snapshot. */
export function memo<T>(snapshot: Snapshot, key: string, compute: () => T): T {
    if (!snapshot.memo.has(key)) snapshot.memo.set(key, compute());
    return snapshot.memo.get(key) as T;
}
