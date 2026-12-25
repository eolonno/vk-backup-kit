import { getApp } from '#lib/server/app.ts';
import { peopleFilter } from '#lib/server/http/params.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ url }) => {
    const filter = peopleFilter(url.searchParams);
    return { filter, list: await (await getApp()).people.list(filter) };
};
