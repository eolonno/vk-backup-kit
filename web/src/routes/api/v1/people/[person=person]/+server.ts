import { api } from '#lib/server/http/api.ts';
import type { RequestEvent } from './$types';

export const GET = api(({ params }: RequestEvent, app) => app.people.profile(params.person));
