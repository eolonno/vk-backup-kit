import { api } from '#lib/server/http/api.ts';
import { integer } from '#lib/server/http/params.ts';

/** People and communities who wrote something, for the filter of the search. */
export const GET = api(async ({ url: { searchParams: query } }, app) => ({
    people: await app.people.find(query.get('q') ?? '', integer(query, 'chat')),
}));
