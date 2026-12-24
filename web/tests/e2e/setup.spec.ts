import { copyFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test } from '@playwright/test';
import { SETUP_DATA, SETUP_URL } from '../../playwright.config.ts';

/** This server starts without a catalog, see `playwright.config.ts`. */
test.use({ baseURL: SETUP_URL });
test.describe.configure({ mode: 'serial' });

const published = join(SETUP_DATA, 'published.sqlite');

function worker(state: string, progress: object | null = null): void {
    const file = join(SETUP_DATA, 'status.json');
    const updated_at = new Date().toISOString();
    writeFileSync(
        `${file}.part`,
        JSON.stringify({ version: 1, state, error: null, updated_at, progress }),
    );
    renameSync(`${file}.part`, file);
}

test.beforeEach(() => rmSync(published, { force: true }));

test('every page leads to the setup page, and the API says why', async ({ page, request }) => {
    worker('waiting');
    for (const path of ['/', '/chats/2002', '/search?q=a', '/stats', '/about']) {
        await page.goto(path);
        await expect(page).toHaveURL(`${SETUP_URL}/setup`);
    }
    await expect(page.getByRole('heading', { name: 'Waiting for your archive' })).toBeVisible();
    await expect(page.getByRole('listitem')).toHaveCount(3);
    await expect(page.getByRole('navigation')).toHaveCount(0);
    expect((await request.get('/api/v1/chats')).status()).toBe(503);
    const health = await request.get('/healthz');
    expect([health.status(), await health.json()]).toEqual([200, { status: 'setup' }]);
});

test('follows the import and then opens the chats', async ({ page }) => {
    worker('waiting');
    await page.goto('/setup');
    worker('importing', { done: 3, total: 4 });
    await expect(page.getByRole('heading', { name: 'Importing' })).toBeVisible();
    await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '75');
    worker('failed');
    await expect(page.getByRole('heading', { name: 'The import failed' })).toBeVisible();

    copyFileSync(join(SETUP_DATA, 'catalog.sqlite'), `${published}.part`);
    renameSync(`${published}.part`, published);
    worker('idle');
    await expect(page).toHaveURL(`${SETUP_URL}/`);
    await expect(page.getByTestId('chat-list').getByRole('link')).toHaveCount(5);
    await page.goto('/setup');
    await expect(page).toHaveURL(`${SETUP_URL}/`);
});
