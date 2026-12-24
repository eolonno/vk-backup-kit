import type { Participant } from '#lib/types/api.ts';
import { memo, type SnapshotRepository } from '../repositories/snapshot.ts';

const SHOWN = 30;

export class PeopleService {
    constructor(private readonly snapshots: SnapshotRepository) {}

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
                    else people.set(sender.id, { ...sender });
                }
            return people;
        });
        const list =
            chat === undefined
                ? everyone.values()
                : (snapshot.byId.get(chat)?.senders.values() ?? []);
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
