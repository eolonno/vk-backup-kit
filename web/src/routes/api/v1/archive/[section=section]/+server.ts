import { api } from '#lib/server/http/api.ts';
import { archiveFilter } from '#lib/server/http/params.ts';
import type { RequestEvent } from './$types';

export const GET = api(({ params, url }: RequestEvent, app) =>
    app.archive.section(params.section, archiveFilter(url.searchParams)),
);
