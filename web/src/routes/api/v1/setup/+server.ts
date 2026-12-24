import { api } from '#lib/server/http/api.ts';

/** Works without a catalog. The setup page asks here until there is one. */
export const GET = api((_event, app) => app.setup.info());
