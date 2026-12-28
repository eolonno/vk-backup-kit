import { copyFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test } from '@playwright/test';
import { PREFIX_SETUP_URL, SETUP_DATA, SETUP_URL } from '../../playwright.config.ts';

/** This server starts without a catalog, see `playwright.config.ts`. */
test.use({ baseURL: SETUP_URL });
test.describe.configure({ mode: 'serial' });

const published = join(SETUP_DATA, 'published.sqlite');

function worker(state: string, progress: object | null = null, error: string | null = null): void {
    const file = join(SETUP_DATA, 'status.json');
    const updated_at = new Date().toISOString();
    writeFileSync(
        `${file}.part`,
        JSON.stringify({ version: 1, state, error, updated_at, progress }),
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
});

test('follows the import and then opens the chats', async ({ page }) => {
    worker('waiting');
    await page.goto('/setup');
    worker('importing', { done: 3, total: 4 });
    await expect(page.getByRole('heading', { name: 'Importing' })).toBeVisible();
    await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '75');
    worker('failed', null, 'restore');
    await expect(page.getByRole('heading', { name: 'The worker has a problem' })).toBeVisible();
    await expect(page.getByRole('listitem')).toHaveCount(0);
    worker('failed', null, 'archive');
    await expect(page.getByRole('heading', { name: 'The import failed' })).toBeVisible();
    await expect(page.getByRole('listitem')).toHaveCount(3);

    copyFileSync(join(SETUP_DATA, 'catalog.sqlite'), `${published}.part`);
    renameSync(`${published}.part`, published);
    worker('idle');
    await expect(page).toHaveURL(`${SETUP_URL}/`);
    await expect(page.getByTestId('chat-list').getByRole('link')).toHaveCount(5);
    await page.goto('/setup');
    await expect(page).toHaveURL(`${SETUP_URL}/`);
});

test('a slow first page is loaded once', async ({ page }) => {
    worker('waiting');
    await page.goto('/setup');
    let loads = 0;
    await page.route(`${SETUP_URL}/`, async (route) => {
        loads++;
        await new Promise((resolve) => setTimeout(resolve, 5000));
        await route.continue();
    });
    copyFileSync(join(SETUP_DATA, 'catalog.sqlite'), `${published}.part`);
    renameSync(`${published}.part`, published);
    await expect(page.getByTestId('chat-list')).toBeVisible({ timeout: 15_000 });
    expect(loads).toBe(1);
});

test('the chats are there after an unknown address', async ({ page }) => {
    await page.goto('/nothing-here');
    copyFileSync(join(SETUP_DATA, 'catalog.sqlite'), `${published}.part`);
    renameSync(`${published}.part`, published);
    await page.getByRole('link', { name: 'Go to the start page' }).click();
    await expect(page.getByTestId('chat-list').getByRole('link')).toHaveCount(5);
});

test('other pages do not bring the chat list again', async ({ page }) => {
    copyFileSync(join(SETUP_DATA, 'catalog.sqlite'), `${published}.part`);
    renameSync(`${published}.part`, published);
    await page.goto('/');
    const data = page.waitForResponse((response) => response.url().includes('/stats/__data.json'));
    await page.locator('a[href="/stats"]').first().click();
    const body = await (await data).text();
    expect(JSON.parse(body.split('\n')[0]!).nodes[0]?.type ?? 'skip').toBe('skip');
    await expect(page.getByTestId('chat-list').getByRole('link')).toHaveCount(5);
});

test('leads to the setup page and back under a path of its own', async ({ page }) => {
    worker('waiting');
    for (const path of ['/', '/chats/2002/media', '/about']) {
        await page.goto(PREFIX_SETUP_URL + path);
        await expect(page).toHaveURL(`${PREFIX_SETUP_URL}/setup`);
    }
    copyFileSync(join(SETUP_DATA, 'catalog.sqlite'), published);
    await expect(page).toHaveURL(`${PREFIX_SETUP_URL}/`);
    await expect(page.getByTestId('chat-list').getByRole('link')).toHaveCount(5);
    await page.goto(`${PREFIX_SETUP_URL}/setup`);
    await expect(page).toHaveURL(`${PREFIX_SETUP_URL}/`);
});
