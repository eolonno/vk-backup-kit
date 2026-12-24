import { api } from '#lib/server/http/api.ts';
import { limit, searchFilter } from '#lib/server/http/params.ts';

export const GET = api(({ url: { searchParams: query } }, app) =>
    app.search.search(searchFilter(query), limit(query, 30, 100), query.get('cursor')),
);
