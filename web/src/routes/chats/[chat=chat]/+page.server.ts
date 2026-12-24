import { getApp } from '#lib/server/app.ts';
import { messagePosition } from '#lib/server/http/params.ts';
import type { Position } from '#lib/server/repositories/messages.ts';
import type { PageServerLoad } from './$types';

/** `?m=<message>` and `?date=<day>` open the chat at that place. */
export const load: PageServerLoad = async ({ params, url }) => {
    const app = await getApp();
    const message = url.searchParams.get('m');
    const position: Position = message
        ? { at: 'around', id: message }
        : messagePosition(new URLSearchParams({ date: url.searchParams.get('date') ?? '' }));
    return { page: app.messages.page(params.chat, 60, position), highlight: message !== null };
};
