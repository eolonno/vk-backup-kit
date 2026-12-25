import { api } from '#lib/server/http/api.ts';
import { peopleFilter } from '#lib/server/http/params.ts';

/** Everyone the archive knows, also those who never wrote. */
export const GET = api(({ url }, app) => app.people.list(peopleFilter(url.searchParams)));
