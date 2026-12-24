import { getApp } from '#lib/server/app.ts';
import { searchFilter } from '#lib/server/http/params.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ url }) => {
    const app = await getApp();
    const filter = searchFilter(url.searchParams);
    const { sender } = filter;
    return {
        filter,
        senderName: typeof sender === 'number' ? (await app.people.get(sender))?.name : undefined,
        page: await app.search.search(filter, 30, null),
    };
};
