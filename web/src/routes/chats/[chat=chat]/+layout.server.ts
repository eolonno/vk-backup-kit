import { getApp } from '#lib/server/app.ts';
import type { LayoutServerLoad } from './$types';

export const load: LayoutServerLoad = async ({ params }) => ({
    chat: await (await getApp()).chats.get(params.chat),
});
