import { getApp } from '#lib/server/app.ts';
import { dailyCounts } from '#lib/features/activity.ts';
import { memo } from '#lib/server/repositories/snapshot.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async () => {
    const app = await getApp();
    const snapshot = await app.snapshots.get();
    return memo(snapshot, 'home', () => {
        const dated = snapshot.chats.filter((chat) => chat.lastTs);
        const first = Math.min(...dated.map((chat) => chat.firstTs));
        const last = Math.max(...dated.map((chat) => chat.lastTs));
        return {
            totals: {
                messages: snapshot.chats.reduce((sum, chat) => sum + chat.messages, 0),
                files: snapshot.files.reduce((sum, kind) => sum + kind.files, 0),
            },
            range: dated.length ? { from: app.clock.date(first), to: app.clock.date(last) } : null,
            activity: dailyCounts(snapshot.chats),
        };
    });
};
