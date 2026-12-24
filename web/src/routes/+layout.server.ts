import { redirect } from '@sveltejs/kit';
import { getApp } from '#lib/server/app.ts';
import { VERSION } from '#lib/server/services/chats.ts';
import type { LayoutServerLoad } from './$types';

/** The chat list is needed on every page, so it comes with the first one. */
export const load: LayoutServerLoad = async ({ route }) => {
    const { chats, clock, setup } = await getApp();
    if (route.id === '/setup')
        return {
            chats: [],
            info: { version: VERSION, hasText: false, timezone: clock.timezone },
        };
    if (setup.catalog() !== 'ready') redirect(307, '/setup');
    return { chats: await chats.list(), info: await chats.info() };
};
