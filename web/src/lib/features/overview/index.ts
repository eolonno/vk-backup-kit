import { t } from '#lib/i18n/index.ts';
import { defineFeature } from '../types.ts';
import type { OverviewData } from './server.ts';

export const overview = defineFeature<OverviewData>({
    id: 'overview',
    scope: 'archive',
    title: () => t.overview.title,
    page: () => import('./Overview.svelte'),
});
