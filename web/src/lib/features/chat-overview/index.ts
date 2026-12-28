import { t } from '#lib/i18n/index.ts';
import { defineFeature } from '../types.ts';
import type { ChatOverviewData } from './server.ts';

export const chatOverview = defineFeature<ChatOverviewData>({
    id: 'chat-overview',
    scope: 'chat',
    title: () => t.overview.title,
    page: () => import('./ChatOverview.svelte'),
});
