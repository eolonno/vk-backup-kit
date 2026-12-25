import { MEDIA_KINDS, PEOPLE_KINDS, type MediaKind, type PeopleKind } from '#lib/types/api.ts';
import { BadRequest } from '../errors.ts';
import type { MediaPosition } from '../repositories/media.ts';
import type { Position } from '../repositories/messages.ts';
import type { SearchFilter } from '../services/search.ts';
import { isIsoDate } from '../time.ts';

type Query = Pick<URLSearchParams, 'get' | 'has'>;

export function integer(query: Query, name: string): number | undefined {
    const value = query.get(name);
    if (value === null || value === '') return undefined;
    if (!/^-?\d{1,15}$/.test(value)) throw new BadRequest(`${name}: must be a number`);
    return Number(value);
}

export function limit(query: Query, fallback: number, max = 200): number {
    return Math.max(1, Math.min(integer(query, 'limit') ?? fallback, max));
}

function date(query: Query, name: string): string | undefined {
    const value = query.get(name);
    if (!value) return undefined;
    if (!isIsoDate(value)) throw new BadRequest(`${name}: must look like 2020-01-31`);
    return value;
}

function only<T extends string>(query: Query, names: readonly T[]): T | undefined {
    const given = names.filter((name) => query.has(name));
    if (given.length > 1) throw new BadRequest(`use only one of ${names.join(', ')}`);
    return given[0];
}

export function messagePosition(query: Query): Position {
    const at = only(query, ['before', 'after', 'around', 'date']);
    if (!at) return { at: 'end' };
    if (at !== 'date') return { at, id: query.get(at)! };
    const day = date(query, 'date');
    return day ? { at: 'date', date: day } : { at: 'end' };
}

export function mediaPosition(query: Query): MediaPosition {
    const at = only(query, ['before', 'after', 'around']);
    const id = at && integer(query, at);
    return id === undefined ? { at: 'newest' } : { at: at!, id };
}

export function mediaKinds(query: Query, fallback: readonly MediaKind[]): MediaKind[] {
    const kinds = query.get('kind')?.split(',').filter(Boolean) ?? [];
    for (const kind of kinds)
        if (!(MEDIA_KINDS as readonly string[]).includes(kind))
            throw new BadRequest(`kind: must be some of ${MEDIA_KINDS.join(', ')}`);
    return kinds.length ? (kinds as MediaKind[]) : [...fallback];
}

export function searchFilter(query: Query): SearchFilter {
    const text = query.get('q') ?? '';
    if (text.length > 200) throw new BadRequest('q: too long');
    return {
        text,
        chat: integer(query, 'chat'),
        sender: query.get('sender') === 'me' ? 'me' : integer(query, 'sender'),
        from: date(query, 'from'),
        to: date(query, 'to'),
    };
}

export function peopleFilter(query: Query): { text: string; kind: PeopleKind; page: number } {
    const text = query.get('q') ?? '';
    if (text.length > 200) throw new BadRequest('q: too long');
    const kind = (query.get('kind') || 'all') as PeopleKind;
    if (!PEOPLE_KINDS.includes(kind))
        throw new BadRequest(`kind: must be one of ${PEOPLE_KINDS.join(', ')}`);
    const page = integer(query, 'page') ?? 1;
    if (page < 1) throw new BadRequest('page: must be 1 or more');
    return { text, kind, page };
}
