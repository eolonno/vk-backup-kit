import { api } from '#lib/server/http/api.ts';

export const GET = api(async ({ request }, { worker }) => ({
    runs: worker ? await worker.runs(request.signal) : [],
}));
