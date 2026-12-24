import { getApp } from '#lib/server/app.ts';
import type { LayoutServerLoad } from './$types';

/** The chat list is needed on every page, so it comes with the first one. */
export const load: LayoutServerLoad = async () => {
    const { chats } = await getApp();
    return { chats: await chats.list(), info: await chats.info() };
};
