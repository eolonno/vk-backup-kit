import type { SearchPage } from '#lib/types/api.ts';
import { BadRequest } from '../errors.ts';
import { searchExpression, type SearchRepository } from '../repositories/search.ts';
import type { SnapshotRepository } from '../repositories/snapshot.ts';
import type { Clock } from '../time.ts';
import { dayToIso, isoToDay } from '../time.ts';

export interface SearchFilter {
    text: string;
    chat?: number;
    /** `me`, or the id of a person or community. */
    sender?: number | 'me';
    /** Local dates, both inclusive. */
    from?: string;
    to?: string;
}

const EMPTY: SearchPage = { hits: [], total: 0, chats: [], next: null };
const KEPT = 20;

export class SearchService {
    /** Sorted ids of recent searches, so that further pages need no second search. */
    readonly #results = new Map<string, Uint32Array>();
    #stamp = '';

    constructor(
        private readonly repository: SearchRepository,
        private readonly snapshots: SnapshotRepository,
        private readonly clock: Clock,
    ) {}

    /** Messages with all the words, newest first. */
    async search(filter: SearchFilter, limit: number, cursor: string | null): Promise<SearchPage> {
        const expression = searchExpression(filter.text);
        if (!expression) return EMPTY;
        const snapshot = await this.snapshots.forThisFile();
        if (this.#stamp !== snapshot.stamp) {
            this.#results.clear();
            this.#stamp = snapshot.stamp;
        }
        const { texts } = snapshot;
        const { chat, sender, from, to } = filter;
        const key = JSON.stringify([expression, chat, sender, from, to]);
        let ids = this.#results.get(key);
        if (!ids) {
            const only = chat === undefined ? null : (snapshot.byId.get(chat)?.index ?? -2);
            const start = from ? this.clock.startOf(from) : 0;
            const end = to ? this.clock.startOf(dayToIso(isoToDay(to) + 1)) : Infinity;
            ids = Uint32Array.from(
                this.repository.matches(expression).filter((id) => {
                    const ts = texts.ts[id];
                    // Added after the snapshot was taken.
                    if (ts === undefined || texts.chat[id] === -1) return false;
                    if (only !== null && texts.chat[id] !== only) return false;
                    if (sender === 'me' && !texts.own[id]) return false;
                    if (typeof sender === 'number' && texts.sender[id] !== sender) return false;
                    if (!ts) return !from && !to; // without a date
                    return ts >= start && ts < end;
                }),
            ).sort((a, b) => texts.ts[b]! - texts.ts[a]! || b - a);
        }
        this.#results.delete(key);
        this.#results.set(key, ids);
        if (this.#results.size > KEPT) this.#results.delete(this.#results.keys().next().value!);

        let begin = 0;
        if (cursor !== null) {
            begin = ids.indexOf(Number(cursor)) + 1;
            if (!begin) throw new BadRequest('cursor: does not belong to this search');
        }
        const page = [...ids.subarray(begin, begin + limit)];
        return {
            hits: this.repository.hits(page, expression),
            total: ids.length,
            chats: cursor === null ? this.#topChats(ids, texts.chat, snapshot.chats) : [],
            next: begin + limit < ids.length ? String(page.at(-1)) : null,
        };
    }

    #topChats(
        ids: Uint32Array,
        chatOf: Int32Array,
        chats: { id: number; title: string; kind: SearchPage['chats'][number]['kind'] }[],
    ): SearchPage['chats'] {
        const counts = new Uint32Array(chats.length);
        for (const id of ids) counts[chatOf[id]!]!++;
        return chats
            .map(({ id, title, kind }, i) => ({ id, title, kind, count: counts[i]! }))
            .filter((chat) => chat.count)
            .sort((a, b) => b.count - a.count)
            .slice(0, 8);
    }
}
