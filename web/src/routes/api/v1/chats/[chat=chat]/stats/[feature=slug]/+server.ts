import { loadFeature } from '#lib/server/features.ts';
import { api } from '#lib/server/http/api.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = api(
    async ({ params }, app) => (await loadFeature(app, 'chat', params.feature, params.chat)).data,
);
