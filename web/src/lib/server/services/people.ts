import type {
    Participant,
    PeopleKind,
    PeoplePage,
    PersonNote,
    PersonProfile,
} from '#lib/types/api.ts';
import { matcher } from '#lib/utils/filter.ts';
import { NotFound } from '../errors.ts';
import {
    memo,
    type ChatFacts,
    type PersonEntry,
    type Snapshot,
    type SnapshotRepository,
} from '../repositories/snapshot.ts';
import type { Clock } from '../time.ts';

const SHOWN = 30;
const PAGE = 60;
/** What VK writes instead of the name of a deleted account. */
const DELETED = /^deleted$/i;

interface Facts {
    id: number;
    /** The one to show comes first. */
    names: string[];
    messages: number;
    firstTs: number;
    lastTs: number;
    chats: { chat: ChatFacts; messages: number }[];
    entries: PersonEntry[];
}

const has = (person: Facts, ...sections: string[]) =>
    person.entries.some((entry) => entry.current && sections.includes(entry.section));

const KINDS: Record<PeopleKind, (person: Facts) => boolean> = {
    all: () => true,
    friends: (person) => has(person, 'friends'),
    requests: (person) => has(person, 'requests'),
    communities: (person) => person.id < 0,
};

/** Everyone in the chats and in the other pages of the archive, except the owner. */
function gather(snapshot: Snapshot): Map<number, Facts> {
    const people = new Map<number, Facts & { named: Map<string, number> }>();
    const owners = new Set<number | null>([null, snapshot.owner]);
    const at = (id: number) => {
        let person = people.get(id);
        if (!person) {
            person = {
                id,
                names: [],
                messages: 0,
                firstTs: 0,
                lastTs: 0,
                chats: [],
                entries: [],
                named: new Map(),
            };
            people.set(id, person);
        }
        return person;
    };
    /** Later names win; one from a chat wins over the lists, which have the date of the event. */
    const name = (id: number, value: string, rank: number) => {
        const text = value.trim();
        const { named } = at(id);
        if (text) named.set(text, Math.max(named.get(text) ?? -Infinity, rank));
    };
    for (const chat of snapshot.chats) {
        if (chat.kind === 'self') owners.add(chat.id);
        for (const sender of chat.senders.values()) {
            if (sender.own) owners.add(sender.id);
            if (sender.id === null) continue;
            const person = at(sender.id);
            person.messages += sender.messages;
            if (sender.firstTs)
                person.firstTs = Math.min(person.firstTs || Infinity, sender.firstTs);
            person.lastTs = Math.max(person.lastTs, sender.lastTs);
            person.chats.push({ chat, messages: sender.messages });
            name(sender.id, sender.name, sender.lastTs);
        }
        if (chat.kind !== 'dm' && chat.kind !== 'community') continue;
        const partner = chat.senders.get(chat.id);
        if (!partner) at(chat.id).chats.push({ chat, messages: 0 });
        // The two are what a chat without a title is called.
        if (!partner?.name && chat.title !== `#${chat.id}` && chat.title !== `chat ${chat.id}`)
            name(chat.id, chat.title, -1);
    }
    for (const entry of snapshot.entries) {
        at(entry.person).entries.push(entry);
        // Below every name from a chat, the newest first.
        name(entry.person, entry.name, entry.ts - 1e12);
    }
    for (const id of owners) if (id !== null) people.delete(id);
    for (const person of people.values()) {
        const ranked = [...person.named].sort(
            ([a, x], [b, y]) => Number(DELETED.test(a)) - Number(DELETED.test(b)) || y - x,
        );
        person.names = ranked.length ? ranked.map(([text]) => text) : [`#${person.id}`];
        person.chats.sort((a, b) => b.messages - a.messages || b.chat.lastTs - a.chat.lastTs);
    }
    return people;
}

export const participant = ({ id, name, own, messages }: Participant): Participant => ({
    id,
    name,
    own,
    messages,
});

export class PeopleService {
    constructor(
        private readonly snapshots: SnapshotRepository,
        private readonly clock: Clock,
    ) {}

    async #everyone(): Promise<Map<number, Facts>> {
        const snapshot = await this.snapshots.get();
        return memo(snapshot, 'everyone', () => gather(snapshot));
    }

    #date(ts: number): string | null {
        return ts ? this.clock.date(ts) : null;
    }

    /** The most active first. */
    async list(filter: {
        text?: string;
        kind?: PeopleKind;
        page?: number;
        size?: number;
    }): Promise<PeoplePage> {
        const { text = '', kind = 'all', size = PAGE } = filter;
        const matches = matcher(text);
        const found = [...(await this.#everyone()).values()]
            .filter((person) => KINDS[kind](person) && person.names.some(matches))
            .sort(
                (a, b) =>
                    b.messages - a.messages ||
                    a.names[0]!.localeCompare(b.names[0]!) ||
                    a.id - b.id,
            );
        const pages = Math.max(1, Math.ceil(found.length / size));
        const page = Math.min(filter.page ?? 1, pages);
        return {
            people: found.slice((page - 1) * size, page * size).map((person) => ({
                id: person.id,
                name: person.names[0]!,
                messages: person.messages,
                lastDate: this.#date(person.lastTs),
                friend: KINDS.friends(person),
            })),
            total: found.length,
            page,
            pages,
        };
    }

    /** Whether there is a page about them. */
    async has(id: number): Promise<boolean> {
        return (await this.#everyone()).has(id);
    }

    async profile(id: number): Promise<PersonProfile> {
        const person = (await this.#everyone()).get(id);
        if (!person) throw new NotFound('no such person');
        const notes = (section: string): PersonNote[] =>
            person.entries
                .filter((entry) => entry.section === section)
                .sort((a, b) => b.ts - a.ts)
                .map(({ text, ts, current }) => ({ text, date: this.#date(ts), current }));
        const friend = notes('friends')[0];
        return {
            id,
            name: person.names[0]!,
            otherNames: person.names.slice(1).filter((name) => !DELETED.test(name)),
            messages: person.messages,
            firstDate: this.#date(person.firstTs),
            lastDate: this.#date(person.lastTs),
            friend: friend ? { current: friend.current, since: friend.date } : null,
            request: has(person, 'requests'),
            subscribed: has(person, 'subscriptions', 'idols'),
            link: `https://vk.com/${id < 0 ? 'club' : 'id'}${Math.abs(id)}`,
            chats: person.chats.map(({ chat, messages }) => ({
                id: chat.id,
                title: chat.title,
                kind: chat.kind,
                messages,
            })),
            gifts: notes('gifts'),
            comments: notes('photo_comments'),
        };
    }

    /** Everyone who wrote something, in all chats or in one, the most active first. */
    async #all(chat?: number): Promise<Participant[]> {
        const snapshot = await this.snapshots.get();
        const everyone = memo(snapshot, 'people', () => {
            const people = new Map<number, Participant>();
            for (const { senders } of snapshot.chats)
                for (const sender of senders.values()) {
                    if (sender.id === null) continue;
                    const known = people.get(sender.id);
                    if (known) known.messages += sender.messages;
                    else people.set(sender.id, participant(sender));
                }
            return people;
        });
        const list =
            chat === undefined
                ? everyone.values()
                : [...(snapshot.byId.get(chat)?.senders.values() ?? [])].map(participant);
        return [...list].sort((a, b) => b.messages - a.messages);
    }

    async find(text: string, chat?: number): Promise<Participant[]> {
        const words = text.toLowerCase().split(/\s+/).filter(Boolean);
        return (await this.#all(chat))
            .filter((p) => p.id !== null && words.every((w) => p.name.toLowerCase().includes(w)))
            .slice(0, SHOWN);
    }

    async get(id: number): Promise<Participant | undefined> {
        return (await this.#all()).find((person) => person.id === id);
    }
}
