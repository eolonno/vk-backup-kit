import { getApp } from '#lib/server/app.ts';
import { archiveFilter } from '#lib/server/http/params.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ params, url }) => {
    const filter = archiveFilter(url.searchParams);
    const { archive } = await getApp();
    return {
        section: params.section,
        filter,
        list: await archive.section(params.section, filter),
    };
};
