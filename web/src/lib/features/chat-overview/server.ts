import type { ChatLoader } from '#lib/server/features.ts';
import type { FileCount } from '#lib/server/repositories/snapshot.ts';
import { participant } from '#lib/server/services/people.ts';
import type { Participant } from '#lib/types/api.ts';
import { dailyCounts, rhythm, type DailyCounts, type Rhythm } from '../activity.ts';
import { summarize, type CoverageData } from '../coverage/server.ts';

export interface ChatOverviewData {
    messages: number;
    own: number;
    firstDate: string | null;
    lastDate: string | null;
    activeDays: number;
    longestStreak: number;
    activity: DailyCounts | null;
    rhythm: Rhythm;
    /** Most active first, at most 100. */
    participants: Participant[];
    participantCount: number;
    media: Omit<CoverageData, 'files'>;
    files: FileCount[];
}

const LISTED = 100;

export const load: ChatLoader<ChatOverviewData> = ({ app: { clock } }, chat) => {
    const activity = dailyCounts([chat]);
    let streak = 0;
    let longestStreak = 0;
    for (const count of activity?.all ?? []) {
        streak = count ? streak + 1 : 0;
        longestStreak = Math.max(longestStreak, streak);
    }
    return {
        messages: chat.messages,
        own: chat.own,
        firstDate: chat.firstTs ? clock.date(chat.firstTs) : null,
        lastDate: chat.lastTs ? clock.date(chat.lastTs) : null,
        activeDays: chat.days.size,
        longestStreak,
        activity,
        rhythm: rhythm([chat]),
        participants: [...chat.senders.values()]
            .sort((a, b) => b.messages - a.messages)
            .slice(0, LISTED)
            .map(participant),
        participantCount: chat.senders.size,
        media: summarize(chat.media.values()),
        files: [...chat.files.values()].sort((a, b) => b.bytes - a.bytes),
    };
};
