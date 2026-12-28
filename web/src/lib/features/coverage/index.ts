import { t } from '#lib/i18n/index.ts';
import { defineFeature } from '../types.ts';
import type { CoverageData } from './server.ts';

export const coverage = defineFeature<CoverageData>({
    id: 'coverage',
    scope: 'archive',
    title: () => t.coverage.title,
    page: () => import('./Coverage.svelte'),
});
