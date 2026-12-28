import { redirect } from '@sveltejs/kit';
import { link } from '#lib/links.ts';
import { getApp } from '#lib/server/app.ts';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async () => {
    const { setup } = await getApp();
    const info = setup.info();
    if (info.catalog === 'ready') redirect(307, link('/'));
    return { setup: info };
};
