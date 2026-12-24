import type { AppInfo, Chat } from '#lib/types/api.ts';
import { NotFound } from '../errors.ts';
import { memo, type ChatFacts, type SnapshotRepository } from '../repositories/snapshot.ts';
import type { Clock } from '../time.ts';
import pkg from '../../../../package.json' with { type: 'json' };

export const VERSION = pkg.version;

export class ChatService {
    constructor(
        private readonly snapshots: SnapshotRepository,
        private readonly clock: Clock,
    ) {}

    /** All chats, the most recent first. */
    async list(): Promise<Chat[]> {
        const snapshot = await this.snapshots.get();
        return memo(snapshot, 'chats', () =>
            snapshot.chats
                .map((chat) => this.#shape(chat))
                .sort((a, b) => b.lastTs - a.lastTs || a.id - b.id),
        );
    }

    async info(): Promise<AppInfo> {
        const { hasText } = await this.snapshots.get();
        return { version: VERSION, hasText, timezone: this.clock.timezone };
    }

    async get(id: number): Promise<Chat> {
        const chat = (await this.snapshots.get()).byId.get(id);
        if (!chat) throw new NotFound('no such chat');
        return this.#shape(chat);
    }

    #shape(chat: ChatFacts): Chat {
        return {
            id: chat.id,
            title: chat.title,
            kind: chat.kind,
            messages: chat.messages,
            media: chat.stored,
            lastTs: chat.lastTs,
            firstDate: chat.firstTs ? this.clock.date(chat.firstTs) : null,
            lastDate: chat.lastTs ? this.clock.date(chat.lastTs) : null,
            preview: chat.preview,
        };
    }
}
