import { api } from '#lib/server/http/api.ts';

export const GET = api(async ({ request }, { config, worker }) => ({
    runs: worker && config.login ? await worker.runs(request.signal) : [],
}));
