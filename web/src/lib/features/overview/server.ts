import type { ArchiveLoader } from '#lib/server/features.ts';
import type { ChatKind } from '#lib/types/api.ts';
import { dailyCounts, rhythm, type DailyCounts, type Rhythm } from '../activity.ts';

export interface TopChat {
    id: number;
    title: string;
    kind: ChatKind;
    messages: number;
    own: number;
    media: number;
}

export interface OverviewData {
    chats: number;
    messages: number;
    own: number;
    media: number;
    files: number;
    bytes: number;
    people: number;
    activeDays: number;
    activity: DailyCounts | null;
    rhythm: Rhythm;
    topByMessages: TopChat[];
    topByMedia: TopChat[];
}

const TOP = 12;

export const load: ArchiveLoader<OverviewData> = ({ snapshot: { chats, files } }) => {
    const people = new Set<number | null>();
    let messages = 0;
    let own = 0;
    let media = 0;
    for (const chat of chats) {
        messages += chat.messages;
        own += chat.own;
        media += chat.stored;
        for (const sender of chat.senders.values())
            if (!sender.own && sender.id !== null && sender.id > 0) people.add(sender.id);
    }
    const activity = dailyCounts(chats);
    const top = (value: (chat: TopChat) => number) =>
        chats
            .map(({ id, title, kind, messages, own, stored }) => ({
                id,
                title,
                kind,
                messages,
                own,
                media: stored,
            }))
            .filter((chat) => value(chat) > 0)
            .sort((a, b) => value(b) - value(a))
            .slice(0, TOP);
    return {
        chats: chats.length,
        messages,
        own,
        media,
        files: files.reduce((sum, f) => sum + f.files, 0),
        bytes: files.reduce((sum, f) => sum + f.bytes, 0),
        people: people.size,
        activeDays: activity?.all.filter(Boolean).length ?? 0,
        activity,
        rhythm: rhythm(chats),
        topByMessages: top((chat) => chat.messages),
        topByMedia: top((chat) => chat.media),
    };
};
