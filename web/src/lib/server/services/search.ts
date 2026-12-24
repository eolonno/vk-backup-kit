import type { Database } from 'bun:sqlite';
import type { SearchPage } from '#lib/types/api.ts';
import type { Catalog } from '../db/catalog.ts';
import { BadRequest } from '../errors.ts';
import { searchExpression, type Match, type SearchRepository } from '../repositories/search.ts';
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
    /** Sorted results of recent searches, so that further pages need no second search. */
    readonly #results = new Map<string, Match[]>();
    #stamp = '';

    constructor(
        private readonly repository: SearchRepository,
        private readonly catalog: Catalog,
        private readonly clock: Clock,
    ) {}

    /** Messages with all the words, newest first. */
    search(filter: SearchFilter, limit: number, cursor: string | null): SearchPage {
        const expression = searchExpression(filter.text);
        if (!expression) return EMPTY;
        // Ids mean nothing in another version of the catalog, so everything here comes from one.
        const stamp = this.catalog.stamp();
        const { db } = this.catalog;
        if (this.#stamp !== stamp) {
            this.#results.clear();
            this.#stamp = stamp;
        }
        const { chat, sender, from, to } = filter;
        const key = JSON.stringify([expression, chat, sender, from, to]);
        let found = this.#results.get(key);
        if (!found) {
            const start = from ? this.clock.startOf(from) : 0;
            const end = to ? this.clock.startOf(dayToIso(isoToDay(to) + 1)) : Infinity;
            found = this.repository
                .matches(db, expression)
                .filter((match) => {
                    if (chat !== undefined && match.chat !== chat) return false;
                    if (sender === 'me' && !match.own) return false;
                    if (typeof sender === 'number' && match.sender !== sender) return false;
                    if (!match.ts) return !from && !to; // without a date
                    return match.ts >= start && match.ts < end;
                })
                .sort((a, b) => b.ts - a.ts || b.id - a.id);
        }
        this.#results.delete(key);
        this.#results.set(key, found);
        if (this.#results.size > KEPT) this.#results.delete(this.#results.keys().next().value!);

        let begin = 0;
        if (cursor !== null) {
            begin = found.findIndex((match) => match.id === Number(cursor)) + 1;
            if (!begin) throw new BadRequest('cursor: does not belong to this search');
        }
        const page = found.slice(begin, begin + limit).map((match) => match.id);
        return {
            hits: this.repository.hits(db, page, expression),
            total: found.length,
            chats: cursor === null ? this.#topChats(db, found) : [],
            next: begin + limit < found.length ? String(page.at(-1)) : null,
        };
    }

    #topChats(db: Database, found: Match[]): SearchPage['chats'] {
        const counts = new Map<number, number>();
        for (const { chat } of found) counts.set(chat, (counts.get(chat) ?? 0) + 1);
        return [...counts]
            .sort((a, b) => b[1] - a[1])
            .slice(0, 8)
            .flatMap(([id, count]) => {
                const chat = this.repository.chat(db, id);
                return chat ? { id, ...chat, count } : [];
            });
    }
}
