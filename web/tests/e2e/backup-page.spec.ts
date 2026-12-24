import { mkdirSync, rmSync } from 'node:fs';
import { createServer, type Server } from 'node:http';
import { dirname } from 'node:path';
import { expect, test } from '@playwright/test';
import { BACKUP_SOCKET, BACKUP_URL } from '../../playwright.config.ts';

/** A made-up worker, so that the tests decide what happens and nothing is downloaded. */
test.use({ baseURL: BACKUP_URL, httpCredentials: { username: 'me', password: 'right' } });
test.describe.configure({ mode: 'serial' });

const IDLE = {
    version: '0.1.0',
    state: 'idle',
    error: null as string | null,
    started_at: null,
    progress: null as { done: number; total: number } | null,
    job: null as { id: number; action: string } | null,
    last_job: null as { id: number; action: string; result: string; finished_at: string } | null,
};
let status = IDLE;
let runs: object[] = [];
let refuse: string | null = null;
let posts: { path: string; body: unknown }[] = [];
let server: Server;

test.beforeEach(async () => {
    [status, runs, refuse, posts] = [IDLE, [], null, []];
    server = createServer((request, response) => {
        let body = '';
        request.on('data', (chunk) => (body += chunk));
        request.on('end', () => {
            const reply = (code: number, data: object) => {
                response.writeHead(code, { 'Content-Type': 'application/json' });
                response.end(JSON.stringify(data));
            };
            if (request.url === '/status') return reply(200, status);
            if (request.url === '/runs') return reply(200, { runs });
            posts.push({ path: request.url!, body: JSON.parse(body) });
            if (refuse) return reply(409, { error: refuse });
            if (request.url === '/jobs')
                status = {
                    ...IDLE,
                    state: 'fetching',
                    progress: { done: 30, total: 1200 },
                    job: { id: 1, action: 'fetch' },
                };
            reply(202, { ok: true });
        });
    });
    mkdirSync(dirname(BACKUP_SOCKET), { recursive: true });
    rmSync(BACKUP_SOCKET, { force: true });
    await new Promise<void>((done) => server.listen(BACKUP_SOCKET, done));
});
test.afterEach(async () => {
    server.closeAllConnections();
    await new Promise((done) => server.close(done));
});

test('starts a download, follows it and stops it', async ({ page }) => {
    await page.goto('/backup');
    const now = page.getByTestId('backup-status');
    await expect(now.getByRole('heading', { name: 'Nothing is running' })).toBeVisible();
    await expect(page.getByText('Nothing has run yet.')).toBeVisible();

    await page.getByLabel('Photos').check();
    await page.getByLabel('Voice messages').check();
    await page.getByRole('button', { name: 'Download what is missing' }).click();
    await expect(now.getByRole('heading', { name: 'Downloading from VK' })).toBeVisible();
    await expect(now.getByText('30 of 1,200')).toBeVisible();
    expect(posts).toEqual([
        { path: '/jobs', body: { action: 'fetch', kinds: ['photo', 'voice'] } },
    ]);
    for (const name of ['Download what is missing', 'Import now', 'Check stored files'])
        await expect(page.getByRole('button', { name })).toBeDisabled();

    await now.getByRole('button', { name: 'Stop' }).click();
    await expect(now.getByRole('button', { name: 'Stopping…' })).toBeDisabled();
    expect(posts.at(-1)).toEqual({ path: '/stop', body: {} });
    const at = '2026-03-04T10:05:00+00:00';
    status = {
        ...IDLE,
        last_job: { id: 1, action: 'fetch', result: 'stopped', finished_at: at },
    };
    runs = [
        {
            command: 'fetch',
            started_at: '2026-03-04T10:00:00+00:00',
            finished_at: at,
            result: 'stopped',
        },
    ];
    await expect(page.getByTestId('last-job')).toHaveText(
        /Last job:\s*Download\s*Stopped\s*4 Mar 2026, 13:05/,
    );
    await expect(page.getByTestId('history').getByRole('row').nth(1)).toHaveText(
        /Download\s*4 Mar 2026, 13:00\s*5:00\s*Stopped/,
    );
    await expect(page.getByRole('button', { name: 'Import now' })).toBeEnabled();
});

test('all types are the default, and other jobs have none', async ({ page }) => {
    await page.goto('/backup');
    refuse = 'busy'; // so that the page stays as it is
    for (const name of ['Try failed files again', 'Import now', 'Check stored files'])
        await page.getByRole('button', { name }).click();
    await page.getByRole('button', { name: 'Update metadata' }).click();
    await expect(page.getByText('Something else is running').first()).toBeVisible();
    await expect.poll(() => posts.length).toBe(4);
    expect(posts.map((post) => post.body)).toEqual([
        { action: 'retry' },
        { action: 'import' },
        { action: 'verify' },
        { action: 'metadata' },
    ]);
});

test('says what is wrong', async ({ page }) => {
    status = { ...IDLE, state: 'failed', error: 'stopped' };
    await page.goto('/backup');
    const title = (name: string) => page.getByRole('heading', { name });
    await expect(title('An import was stopped')).toBeVisible();
    status = { ...IDLE, state: 'failed', error: 'archive' };
    await expect(title('An archive cannot be read')).toBeVisible();
    status = { ...IDLE, state: 'failed', error: 'restore' };
    await expect(title('The worker has a problem')).toBeVisible();
    status = { ...IDLE, state: 'something new' };
    await expect(title('The worker is busy')).toBeVisible();
});

test('a worker that goes away and comes back', async ({ page }) => {
    await page.goto('/backup');
    let broken = true;
    await page.route('**/api/v1/backup', (route) =>
        broken ? route.fulfill({ status: 502, json: { error: 'x' } }) : route.continue(),
    );
    await expect(page.getByRole('heading', { name: 'The worker does not answer' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Import now' })).toBeDisabled();
    broken = false;
    await expect(page.getByRole('heading', { name: 'Nothing is running' })).toBeVisible();
});

test.describe('on a small phone', () => {
    test.use({ viewport: { width: 320, height: 640 } });

    test('nothing is wider than the screen', async ({ page }) => {
        const at = '2026-12-30T10:00:00+00:00';
        runs = ['fetch', 'verify', 'organize'].map((command) => ({
            command,
            started_at: at,
            finished_at: at,
            result: 'errors',
        }));
        status = {
            ...IDLE,
            state: 'fetching',
            progress: { done: 170031, total: 170031 },
            job: { id: 1, action: 'fetch' },
        };
        await page.goto('/backup');
        await expect(page.getByTestId('history')).toBeVisible();
        const wide = () =>
            page.evaluate(() =>
                [...document.querySelectorAll('main *, [role=dialog] *')]
                    .filter((e) => e.getBoundingClientRect().right > innerWidth + 1)
                    .map((e) => e.outerHTML.slice(0, 120)),
            );
        expect(await wide()).toEqual([]);
        await page.getByTestId('sidebar-toggle').click();
        const links = page.getByRole('dialog').getByRole('navigation', { name: 'Main' });
        await expect(links.getByRole('link', { name: 'About' })).toBeInViewport({ ratio: 1 });
        expect(await links.evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true);
    });
});

test('an unclear answer is not repeated', async ({ page }) => {
    await page.goto('/backup');
    let sent = 0;
    await page.route('**/api/v1/backup/jobs', (route) => {
        sent++;
        return route.fulfill({ status: 502, json: { error: 'the worker does not answer' } });
    });
    await page.getByRole('button', { name: 'Import now' }).click();
    await expect(page.getByText('No clear answer.')).toBeVisible();
    await page.waitForTimeout(2500);
    expect(sent).toBe(1);
});
