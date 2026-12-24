import { getApp } from '#lib/server/app.ts';
import { VERSION } from '#lib/server/services/chats.ts';
import type { LayoutServerLoad } from './$types';

/**
 * The chat list is needed on every page, so it comes with the first one. Using the route here would
 * send it again with every other page; `hooks.server.ts` leads to the setup page instead.
 */
export const load: LayoutServerLoad = async () => {
    const { chats, clock, setup } = await getApp();
    if (setup.catalog() !== 'ready')
        return {
            chats: [],
            info: { version: VERSION, hasText: false, timezone: clock.timezone },
        };
    return { chats: await chats.list(), info: await chats.info() };
};
