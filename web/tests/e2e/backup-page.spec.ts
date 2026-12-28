import { mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { createServer, type Server } from 'node:http';
import { dirname } from 'node:path';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { BACKUP_SOCKET, BACKUP_URL, PREFIX_BACKUP_URL } from '../../playwright.config.ts';
import type { Setting, SettingsInfo, SettingValue } from '../../src/lib/types/api.ts';

const setting = (key: string, value: SettingValue, more: Partial<Setting> = {}): Setting => ({
    ...{ key, value, source: 'default', variable: null, hidden: false, editable: true },
    ...more,
});
const settingsNow = (): SettingsInfo => ({
    settings: [
        setting('scope.attachment_types', []),
        setting('scope.include_chats', ['Fam*', 7]),
        setting('fetch.interval_s', 1),
        setting('export.owner_name', ''),
        setting('viewer.timezone', 'UTC', {
            source: 'environment',
            variable: 'VKBACKUP_VIEWER_TIMEZONE',
        }),
        setting('viewer.prefer_enriched', true),
    ],
    text: '# mine\n[storage]\n#:hidden 1\n',
    version: 'v1',
    writable: true,
});

/** A made-up worker, so that the tests decide what happens and nothing is downloaded. */
test.use({ baseURL: BACKUP_URL });
test.describe.configure({ mode: 'default' }); // one after another: they share the socket

const IDLE = {
    version: '0.1.0',
    state: 'idle',
    error: null as string | null,
    started_at: null,
    progress: null as { done: number; total: number } | null,
    job: null as { id: number; action: string } | null,
    last_job: null as { id: number; action: string; result: string; finished_at: string } | null,
    imports: 0,
};
let status = IDLE;
let runs: object[] = [];
let refuse: string | null = null;
let posts: { path: string; body: unknown }[] = [];
let plans: { files: number; seconds: number }[] = [];
let planDelay = 0;
/** Null for a worker that is too old for a schedule. */
let planned: { schedule: object; next: object; timezone: string; version?: string } | null = null;
/** Null for a worker that is too old for settings. */
let settings: SettingsInfo | null = null;
/** Answers the next change of the settings with this, instead of saving it. */
let refuseSettings: { code: number; body: object } | null = null;
/** Bytes of the archives that arrived, and whether the worker stops reading in the middle. */
let uploads: { bytes: number; complete: boolean }[] = [];
let standStill = false;
/** How long the worker checks an archive that has arrived. */
let uploadDelay = 0;
/** Lets a worker that stands still go on. */
let goOn = () => {};
/** Refuses at the first bytes, as the worker does when the disk is full. */
let refuseEarly = false;
let server: Server;

test.beforeEach(async () => {
    [status, runs, refuse, posts, plans, planDelay] = [IDLE, [], null, [], [], 0];
    [uploads, standStill, refuseEarly] = [[], false, false];
    planned = { schedule: {}, next: {}, timezone: 'UTC+03:00' };
    uploadDelay = 0;
    [settings, refuseSettings] = [settingsNow(), null];
    server = createServer((request, response) => {
        if (request.url === '/upload') {
            const upload = { bytes: 0, complete: false };
            uploads.push(upload);
            if (refuseEarly) {
                response.writeHead(409, { 'Content-Type': 'application/json' });
                response.end(JSON.stringify({ error: 'no_space' }));
                request.resume();
                return;
            }
            request.on('data', (chunk: Buffer) => {
                upload.bytes += chunk.length;
                if (standStill) request.pause();
                goOn = () => {
                    standStill = false;
                    request.resume();
                };
            });
            request.on('close', () => (upload.complete = request.complete));
            request.on('end', () => {
                setTimeout(() => {
                    response.writeHead(refuse ? 409 : 202, { 'Content-Type': 'application/json' });
                    response.end(JSON.stringify(refuse ? { error: refuse } : { ok: true }));
                }, uploadDelay);
            });
            return;
        }
        let body = '';
        request.on('data', (chunk) => (body += chunk));
        request.on('end', () => {
            const reply = (code: number, data: object) => {
                response.writeHead(code, { 'Content-Type': 'application/json' });
                response.end(JSON.stringify(data));
            };
            if (request.url === '/status') return reply(200, status);
            if (request.url === '/runs') return reply(200, { runs });
            if (request.url === '/schedule' && request.method === 'GET')
                return planned ? reply(200, planned) : reply(404, { error: 'not_found' });
            if (request.url === '/settings' && request.method === 'GET')
                return settings ? reply(200, settings) : reply(404, { error: 'not_found' });
            posts.push({ path: request.url!, body: JSON.parse(body) });
            if (request.url === '/settings') {
                if (refuseSettings) {
                    const { code, body: refusal } = refuseSettings;
                    refuseSettings = null;
                    return reply(code, refusal);
                }
                const sent = JSON.parse(body) as { values?: Record<string, SettingValue> };
                const changed = settings!.settings.map((s) =>
                    sent.values && s.key in sent.values ? { ...s, value: sent.values[s.key]! } : s,
                );
                settings = { ...settings!, settings: changed, version: 'v2' };
                return reply(200, { ok: true, version: 'v2' });
            }
            if (refuse) return reply(409, { error: refuse });
            if (request.url === '/schedule') {
                const sent = JSON.parse(body) as Record<string, object> & { version?: string };
                if (sent.version && sent.version !== planned!.version)
                    return reply(409, { error: 'changed' });
                const rules = Object.entries(
                    sent.version ? (sent.schedule as Record<string, object>) : sent,
                );
                const schedule = rules.map(([action, rule]) => [action, { on: 0, ...rule }]);
                planned = { ...planned!, schedule: Object.fromEntries(schedule) as object };
            }
            if (request.url === '/plan') {
                const plan = plans.shift() ?? { files: 0, seconds: 0 };
                return void setTimeout(() => reply(200, plan), planDelay);
            }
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
    expect(posts.at(-1)).toEqual({ path: '/stop', body: { id: 1 } });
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

const card = (page: Page) => page.getByTestId('backup-status');
const heading = (page: Page, name: string) => card(page).getByRole('heading', { name });
const FETCHING = { ...IDLE, state: 'fetching', job: { id: 1, action: 'fetch' } };

test('a new job with an old number can be stopped', async ({ page }) => {
    status = FETCHING;
    await page.goto('/backup');
    await card(page).getByRole('button', { name: 'Stop' }).click();
    await expect(card(page).getByRole('button', { name: 'Stopping…' })).toBeDisabled();
    status = IDLE; // the worker was restarted, and counts from 1 again
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    status = FETCHING;
    await expect(card(page).getByRole('button', { name: 'Stop', exact: true })).toBeEnabled();
});

test('a refused stop can be repeated', async ({ page }) => {
    status = FETCHING;
    refuse = 'no_job';
    await page.goto('/backup');
    await card(page).getByRole('button', { name: 'Stop' }).click();
    await expect(page.getByText('There is no job to stop.')).toBeVisible();
    await expect(card(page).getByRole('button', { name: 'Stop', exact: true })).toBeEnabled();
});

test('the history follows a job with an old number', async ({ page }) => {
    const ended = (finished_at: string) => ({
        ...IDLE,
        last_job: { id: 1, action: 'verify', result: 'done', finished_at },
    });
    status = ended('2026-03-04T10:05:00+00:00');
    await page.goto('/backup');
    await expect(page.getByText('Nothing has run yet.')).toBeVisible();
    runs = [
        {
            command: 'verify',
            started_at: '2026-03-04T11:00:00+00:00',
            finished_at: 'broken',
            result: 'done',
        },
    ];
    status = ended('2026-03-04T11:05:00+00:00');
    await expect(page.getByTestId('history')).toContainText('Check stored files');
    await expect(page.getByTestId('history')).not.toContainText('NaN');
});

test('a late answer does not replace a newer one', async ({ page }) => {
    await page.goto('/backup');
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    const { promise: released, resolve: release } = Promise.withResolvers<null>();
    const { promise: held, resolve: hold } = Promise.withResolvers<null>();
    let first = true;
    await page.route('**/api/v1/backup', async (route) => {
        if (!first) return route.continue();
        first = false;
        const response = await route.fetch();
        expect(response.status()).toBe(200);
        hold(null);
        await released;
        await route.fulfill({ response });
    });
    await held;
    await page.getByRole('button', { name: 'Download what is missing' }).click();
    await expect(heading(page, 'Downloading from VK')).toBeVisible();
    release(null);
    await page.waitForTimeout(500); // less than the time to the next look
    expect(await heading(page, 'Downloading from VK').isVisible()).toBe(true);
});

test('a job that has not begun yet', async ({ page }) => {
    status = { ...IDLE, job: { id: 1, action: 'verify' } };
    await page.goto('/backup');
    await expect(heading(page, 'Starting soon')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Import now' })).toBeDisabled();
});

test('a job after a time without an answer can be stopped', async ({ page }) => {
    status = FETCHING;
    await page.goto('/backup');
    await card(page).getByRole('button', { name: 'Stop' }).click();
    await expect(card(page).getByRole('button', { name: 'Stopping…' })).toBeDisabled();
    let away = true;
    await page.route('**/api/v1/backup', (route) =>
        away ? route.fulfill({ status: 502, json: { error: 'x' } }) : route.continue(),
    );
    await expect(heading(page, 'The worker does not answer')).toBeVisible();
    away = false; // restarted meanwhile, with a new job 1
    await expect(card(page).getByRole('button', { name: 'Stop', exact: true })).toBeEnabled();
});

test('the history is tried again, but not loaded at every look', async ({ page }) => {
    let asked = 0;
    await page.route('**/api/v1/backup/runs', (route) =>
        ++asked === 1 ? route.fulfill({ status: 502, json: { error: 'x' } }) : route.continue(),
    );
    await page.goto('/backup');
    await expect(page.getByText('Nothing has run yet.')).toBeVisible();
    await page.waitForTimeout(4500);
    expect(asked).toBe(2);
});

test('the focus stays on the page when Stop disappears', async ({ page }) => {
    status = FETCHING;
    await page.goto('/backup');
    await card(page).getByRole('button', { name: 'Stop' }).focus();
    status = IDLE;
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    await expect(card(page)).toBeFocused();
});

test.describe('on a phone', () => {
    test.use({ viewport: { width: 375, height: 640 } });

    test('an accepted job shows the status, but not to a user who scrolls', async ({ page }) => {
        await page.goto('/backup');
        const button = page.getByRole('button', { name: 'Update metadata' });
        const { promise: released, resolve: release } = Promise.withResolvers<null>();
        await page.route('**/api/v1/backup/jobs', async (route) => {
            await released;
            await route.fulfill({ status: 202, json: { ok: true } });
        });
        await button.click();
        // Up, because the page may already be at its end. The status stays out of view.
        const before = (await button.boundingBox())!.y;
        await page.mouse.move(180, 400);
        await page.mouse.wheel(0, -150);
        await expect
            .poll(async () => (await button.boundingBox())!.y)
            .toBeGreaterThan(before + 100);
        await expect(heading(page, 'Nothing is running')).not.toBeInViewport();
        release(null);
        await expect(button).toBeEnabled();
        await expect(heading(page, 'Nothing is running')).not.toBeInViewport();
        await page.unroute('**/api/v1/backup/jobs');
        await button.click();
        await expect(heading(page, 'Downloading from VK')).toBeInViewport();
    });

    test('the page does not jump when a job is refused', async ({ page }) => {
        refuse = 'busy';
        await page.goto('/backup');
        const button = page.getByRole('button', { name: 'Update metadata' });
        await button.scrollIntoViewIfNeeded();
        const before = (await button.boundingBox())!.y;
        await button.click();
        await expect(page.getByText('Something else is running')).toBeVisible();
        expect(Math.abs((await button.boundingBox())!.y - before)).toBeLessThan(5);
    });
});

test.describe('without JavaScript', () => {
    test.use({ javaScriptEnabled: false });

    test('the page says what it needs', async ({ page }) => {
        await page.goto('/backup');
        // `getByText` leaves out what is inside of `noscript`.
        await expect(page.locator('noscript p')).toBeVisible();
        await expect(page.locator('noscript p')).toHaveText('This page needs JavaScript.');
    });
});

async function choose(page: Page, name: string) {
    await page.getByRole('button', { name: /^Chats:/ }).click();
    await page.getByPlaceholder('Find a chat').last().fill(name.slice(0, 5));
    await page.getByRole('option', { name }).click();
}

test('downloads only the chosen chats', async ({ page }) => {
    await page.goto('/backup');
    await expect(page.getByRole('button', { name: 'Chats: All' })).toBeEnabled();
    await choose(page, 'Alice Example');
    await choose(page, 'Поход в горы');
    await expect(page.getByRole('button', { name: 'Chats: 2 chosen' })).toBeVisible();
    await page.getByRole('button', { name: 'Remove Поход в горы' }).click();
    await page.getByLabel('Photos').check();
    refuse = 'busy'; // so that the page stays as it is
    await page.getByRole('button', { name: 'Download what is missing' }).click();
    await expect.poll(() => posts.length).toBe(1);
    await expect(page.getByRole('button', { name: 'Remove Alice Example' })).toBeEnabled();
    await page.getByRole('button', { name: 'Remove Alice Example' }).click();
    await expect(page.getByRole('button', { name: 'Chats: All' })).toBeVisible();
    await page.getByRole('button', { name: 'Try failed files again' }).click();
    await expect.poll(() => posts.length).toBe(2);
    expect(posts.map(({ body }) => body)).toEqual([
        { action: 'fetch', kinds: ['photo'], chats: [2002] },
        { action: 'retry', kinds: ['photo'] },
    ]);
});

test('a chat with a long name can be removed on a narrow phone', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto('/backup');
    await choose(page, 'Alice Example');
    const remove = page.getByRole('button', { name: 'Remove Alice Example' });
    await remove.evaluate((button) => {
        button.previousElementSibling!.textContent = 'A very long name of a chat '.repeat(5);
    });
    const { x, width } = (await remove.boundingBox())!;
    expect(x + width).toBeLessThanOrEqual(320);
    await remove.click();
    await expect(page.getByRole('button', { name: 'Chats: All' })).toBeVisible();
});

test('estimates a download, and forgets it when the choice changes', async ({ page }) => {
    await page.goto('/backup');
    plans = [
        { files: 252, seconds: 378 },
        { files: 1956, seconds: 7300 },
    ];
    await choose(page, 'Alice Example');
    await page.getByRole('button', { name: 'Estimate' }).click();
    const estimate = page.getByTestId('estimate');
    await expect(estimate).toContainText('252 files');
    await expect(estimate).toContainText('about 6 minutes');
    await expect(estimate).toContainText('1,956 files');
    await expect(estimate).toContainText('about 2 hours');
    expect(posts).toEqual([
        { path: '/plan', body: { action: 'fetch', chats: [2002] } },
        { path: '/plan', body: { action: 'retry', chats: [2002] } },
    ]);
    await page.getByLabel('Photos').check();
    await expect(estimate).toHaveCount(0);
});

test('an estimate for an old choice is not shown', async ({ page }) => {
    await page.goto('/backup');
    const { promise: released, resolve: release } = Promise.withResolvers<null>();
    await page.route('**/api/v1/backup/plan', async (route) => {
        await released;
        await route.fulfill({ json: { files: 5, seconds: 5 } });
    });
    await page.getByRole('button', { name: 'Estimate' }).click();
    await page.getByLabel('Photos').check();
    release(null);
    await page.waitForTimeout(500);
    await expect(page.getByTestId('estimate')).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Estimate' })).toBeEnabled();
});

const archive = (size: number, head = 'PK\x03\x04') => ({
    name: 'Архив.zip',
    mimeType: 'application/zip',
    buffer: Buffer.concat([Buffer.from(head, 'latin1'), Buffer.alloc(size - head.length)]),
});

/** Whether the browser would warn before the page is closed. */
const asksBeforeLeaving = (page: Page) =>
    page.evaluate(() => !dispatchEvent(new Event('beforeunload', { cancelable: true })));

test('uploads an archive', async ({ page }) => {
    await page.goto('/backup');
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    const input = page.getByLabel('Archive to upload');
    await input.setInputFiles(archive(3_000_000));
    await expect(page.getByRole('group', { name: 'Upload an archive' })).toBeFocused();
    await expect(input).toHaveValue(''); // or the same file could not be chosen again
    await expect(page.getByText('The archive was uploaded.')).toBeVisible();
    expect(uploads).toEqual([{ bytes: 3_000_000, complete: true }]);
    expect(posts).toEqual([]);
    await expect(page.getByRole('progressbar', { name: 'Uploading' })).toHaveCount(0);
});

test('jobs and uploads work under a path of its own', async ({ page }) => {
    await page.goto(`${PREFIX_BACKUP_URL}/backup`);
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    await page.getByRole('button', { name: 'Check stored files' }).click();
    await expect.poll(() => posts.map(({ path }) => path)).toEqual(['/jobs']);
    await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
    await expect(page.getByText('The archive was uploaded.')).toBeVisible();
    expect(uploads).toEqual([{ bytes: 1000, complete: true }]);
});

test('an upload is possible while a job runs', async ({ page }) => {
    status = FETCHING;
    await page.goto('/backup');
    await expect(heading(page, 'Downloading from VK')).toBeVisible();
    await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
    await expect(page.getByText('The archive was uploaded.')).toBeVisible();
});

test('another file is not sent at all', async ({ page }) => {
    await page.goto('/backup');
    const input = page.getByLabel('Archive to upload');
    await input.setInputFiles(archive(1000, 'MZ'));
    await expect(page.getByText('This is not a ZIP file.')).toBeVisible();
    expect(uploads).toEqual([]);
    await input.setInputFiles(archive(1000)); // and the next try works
    await expect(page.getByText('The archive was uploaded.')).toBeVisible();
});

for (const [error, text] of [
    ['busy', 'Another upload is still running.'],
    ['not_zip', 'This is not a ZIP file.'],
    ['no_space', 'There is not enough space'],
    ['not_writable', 'The worker cannot write'],
] as const)
    test(`says why an upload was refused: ${error}`, async ({ page }) => {
        refuse = error;
        await page.goto('/backup');
        await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
        await expect(page.getByText(text)).toBeVisible();
    });

test('the reason arrives although a large file is refused at once', async ({ page }) => {
    refuseEarly = true;
    await page.goto('/backup');
    const reason = page.getByText('There is not enough space');
    for (let n = 0; n < 3; n++) {
        await expect(reason).toHaveCount(0, { timeout: 10_000 }); // the message of the last round
        await page.getByLabel('Archive to upload').setInputFiles(archive(10_000_000));
        await expect(reason).toBeVisible();
        await expect(page.getByRole('progressbar', { name: 'Uploading' })).toHaveCount(0);
    }
    expect(uploads).toHaveLength(3);
});

test('an upload shows its progress and can be cancelled', async ({ page }) => {
    standStill = true;
    await page.goto('/backup');
    await page.getByLabel('Archive to upload').setInputFiles(largeArchive());
    await expect(page.getByRole('progressbar', { name: 'Uploading' })).toBeVisible();
    await expect.poll(() => uploads[0]?.bytes ?? 0).toBeGreaterThan(0);
    expect(await asksBeforeLeaving(page)).toBe(true);
    await page.getByRole('button', { name: 'Cancel the upload' }).click();
    await expect(page.getByRole('progressbar', { name: 'Uploading' })).toHaveCount(0);
    await expect(page.getByText('The upload was cancelled.')).toBeVisible();
    expect(await asksBeforeLeaving(page)).toBe(false);
    server.closeIdleConnections();
    await expect.poll(() => uploads.length).toBe(1);
    expect(uploads[0]!.complete).toBe(false);
});

const TWO_PLANS = [
    { files: 5, seconds: 5 },
    { files: 9, seconds: 9 },
];

test('an estimate is forgotten when a job runs that was started elsewhere', async ({ page }) => {
    await page.goto('/backup');
    plans = [...TWO_PLANS];
    await page.getByRole('button', { name: 'Estimate' }).click();
    await expect(page.getByTestId('estimate')).toContainText('5 files');
    await page.waitForTimeout(2500); // a look without any news keeps it
    await expect(page.getByTestId('estimate')).toBeVisible();
    status = FETCHING;
    await expect(heading(page, 'Downloading from VK')).toBeVisible();
    await expect(page.getByTestId('estimate')).toHaveCount(0);
    status = IDLE;
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    await expect(page.getByTestId('estimate')).toHaveCount(0);
});

test('a download drops an estimate that is still on its way', async ({ page }) => {
    await page.goto('/backup');
    [plans, planDelay] = [[...TWO_PLANS], 1000];
    await page.getByRole('button', { name: 'Estimate' }).click();
    await page.getByRole('button', { name: 'Download what is missing' }).click();
    await expect(heading(page, 'Downloading from VK')).toBeVisible();
    await page.waitForTimeout(2500);
    await expect(page.getByTestId('estimate')).toHaveCount(0);
    expect(posts.filter(({ path }) => path === '/plan')).toHaveLength(1);
});

test('the choice is not changed in the middle of an estimate', async ({ page }) => {
    await page.goto('/backup');
    planDelay = 700;
    await page.getByRole('button', { name: 'Estimate' }).click();
    await page.getByLabel('Photos').check();
    await expect(page.getByRole('button', { name: 'Estimate', exact: true })).toBeVisible();
    expect(posts).toEqual([{ path: '/plan', body: { action: 'fetch' } }]);
});

test('an estimate may take longer than other answers', async ({ page }) => {
    test.setTimeout(60_000);
    await page.goto('/backup');
    [plans, planDelay] = [[...TWO_PLANS], 12_500];
    await page.getByRole('button', { name: 'Estimate' }).click();
    await expect(page.getByTestId('estimate')).toContainText('9 files', { timeout: 40_000 });
});

for (const [code, error, text] of [
    [409, 'plan_slow', 'The estimate takes too long here.'],
    [409, 'plan_busy', 'Another estimate is still running.'],
    [403, 'x', 'The site refused this.'],
] as const)
    test(`says why there is no estimate: ${code} ${error}`, async ({ page }) => {
        await page.goto('/backup');
        await page.route('**/api/v1/backup/plan', (route) =>
            route.fulfill({ status: code, json: { error } }),
        );
        await page.getByRole('button', { name: 'Estimate' }).click();
        await expect(page.getByText(text)).toBeVisible();
    });

test('chosen chats are not offered again, and "All" clears the choice', async ({ page }) => {
    await page.goto('/backup');
    await choose(page, 'Alice Example');
    await expect(page.getByTitle('Alice Example', { exact: true })).toBeVisible();
    const picker = page.getByRole('button', { name: /^Chats:/ });
    await picker.click();
    await expect(page.getByRole('option', { name: 'Поход в горы' })).toBeVisible();
    await expect(page.getByRole('option', { name: 'Alice Example' })).toHaveCount(0);
    await page.getByRole('option', { name: 'All', exact: true }).click();
    await expect(page.getByRole('button', { name: 'Chats: All' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Remove Alice Example' })).toHaveCount(0);
});

test('the focus stays with the chats after one is removed', async ({ page }) => {
    await page.goto('/backup');
    await choose(page, 'Alice Example');
    await page.getByRole('button', { name: 'Remove Alice Example' }).focus();
    await page.keyboard.press('Enter');
    await expect(page.getByRole('group', { name: 'Chosen chats' })).toBeFocused();
});

test('a failed estimate can be repeated', async ({ page }) => {
    await page.goto('/backup');
    refuse = 'plan_failed';
    await page.getByRole('button', { name: 'Estimate' }).click();
    await expect(page.getByText('The estimate did not work.')).toBeVisible();
    refuse = null;
    await page.getByRole('button', { name: 'Estimate' }).click();
    await expect(page.getByTestId('estimate')).toContainText('Nothing to download');
});

test('goes on by itself after a proxy has refused some requests', async ({ page }) => {
    await page.goto('/backup');
    let refused = true;
    await page.route('**/api/v1/backup', (route) =>
        refused ? route.fulfill({ status: 401, body: 'who are you?' }) : route.continue(),
    );
    await expect(heading(page, 'The worker does not answer')).toBeVisible();
    refused = false;
    await expect(heading(page, 'Nothing is running')).toBeVisible();
});

test('the focus is not taken from the rest of the page', async ({ page }) => {
    status = FETCHING;
    await page.goto('/backup');
    await expect(heading(page, 'Downloading from VK')).toBeVisible();
    const search = page.getByRole('searchbox', { name: 'Find a chat' });
    await search.focus();
    status = IDLE;
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    await expect(search).toBeFocused();
});

test('the refusal of a proxy is understood', async ({ page }) => {
    await page.goto('/backup');
    await page.route('**/api/v1/backup/jobs', (route) =>
        route.fulfill({ status: 401, contentType: 'text/html', body: '<h1>Who are you?</h1>' }),
    );
    await page.getByRole('button', { name: 'Import now' }).click();
    await expect(page.getByText('The site refused this.')).toBeVisible();
});

test('a clear refusal is not called unclear', async ({ page }) => {
    await page.goto('/backup');
    await page.route('**/api/v1/backup/jobs', (route) =>
        route.fulfill({ status: 403, json: { error: 'x' } }),
    );
    await page.getByRole('button', { name: 'Import now' }).click();
    await expect(page.getByText('The site refused this.')).toBeVisible();
});

test('buttons are off while a request is on its way, and the focus stays', async ({ page }) => {
    await page.goto('/backup');
    const { promise: released, resolve: release } = Promise.withResolvers<null>();
    await page.route('**/api/v1/backup/jobs', async (route) => {
        await released;
        await route.continue();
    });
    await page.getByRole('button', { name: 'Import now' }).press('Enter');
    await expect(page.getByRole('button', { name: 'Import now' })).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Check stored files' })).toBeDisabled();
    await expect(card(page)).toBeFocused();
    release(null);
    await expect(heading(page, 'Downloading from VK')).toBeVisible();
    await expect(card(page)).toBeFocused();
    expect(posts).toHaveLength(1);
});

test('a hidden page and a page that was left do not ask', async ({ page }) => {
    await page.goto('/backup');
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    let asked = 0;
    page.on('request', (request) => {
        if (request.url().endsWith('/api/v1/backup')) asked++;
    });
    await expect.poll(() => asked).toBeGreaterThan(0);
    const hide = (hidden: boolean) =>
        page.evaluate((value) => {
            Object.defineProperty(document, 'hidden', { value, configurable: true });
        }, hidden);
    await hide(true);
    asked = 0;
    await page.waitForTimeout(2600);
    expect(asked).toBe(0);
    await hide(false);
    await expect.poll(() => asked).toBeGreaterThan(0);
    await page.getByRole('link', { name: 'About' }).click();
    await expect(page).toHaveURL(/about/);
    asked = 0;
    await page.waitForTimeout(2600);
    expect(asked).toBe(0);
});

test('a page that was left during a request does not ask again', async ({ page }) => {
    await page.goto('/backup');
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    const { promise: released, resolve: release } = Promise.withResolvers<null>();
    const { promise: held, resolve: hold } = Promise.withResolvers<null>();
    let asked = 0;
    await page.route('**/api/v1/backup', async (route) => {
        asked++;
        hold(null);
        await released;
        await route.continue();
    });
    await held;
    await page.getByRole('link', { name: 'About' }).click();
    await expect(page).toHaveURL(/about/);
    release(null);
    await page.waitForTimeout(2600);
    expect(asked).toBe(1);
});

test('a silent worker does not hold up the page', async ({ page }) => {
    server.removeAllListeners('request');
    const started = Date.now();
    await page.goto('/backup');
    await expect(page.getByRole('button', { name: 'Import now' })).toBeDisabled();
    expect(Date.now() - started).toBeLessThan(5000);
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

const schedule = (page: Page) => page.getByRole('group', { name: 'Schedule' });
const row = (page: Page, name: string) => schedule(page).getByRole('group', { name });
const day = (row: Locator) => row.getByRole('combobox', { name: 'Day', exact: true });

test('nothing is planned until the user does it', async ({ page }) => {
    await page.goto('/backup');
    const verify = row(page, 'Check stored files');
    await expect(verify.getByLabel('How often')).toHaveValue('never');
    await expect(verify.getByLabel('Time')).toHaveCount(0);
    const save = schedule(page).getByRole('button', { name: 'Save' });
    await expect(save).toBeDisabled();
    expect(posts).toEqual([]);

    await verify.getByLabel('How often').selectOption('Every month');
    await day(verify).selectOption('28');
    await verify.getByLabel('Time').fill('04:30');
    const retry = row(page, 'Try failed files again');
    await retry.getByLabel('How often').selectOption('Every week');
    await day(retry).selectOption('Sunday');
    await save.click();
    await expect(page.getByText('The schedule was saved.')).toBeVisible();
    expect(posts).toEqual([
        {
            path: '/schedule',
            body: {
                retry: { every: 'week', on: 7, time: '03:00' },
                verify: { every: 'month', on: 28, time: '04:30' },
            },
        },
    ]);
    await expect(save).toBeDisabled();
    await expect(schedule(page)).toBeFocused();
});

test('shows the schedule and turns it off', async ({ page }) => {
    planned = {
        schedule: { retry: { every: 'day', on: 0, time: '05:15' } },
        next: { retry: '2026-03-09T05:15:00+03:00' },
        timezone: 'UTC+03:00',
    };
    await page.goto('/backup');
    const retry = row(page, 'Try failed files again');
    await expect(retry.getByLabel('How often')).toHaveValue('day');
    await expect(day(retry)).toHaveCount(0);
    await expect(retry.getByLabel('Time')).toHaveValue('05:15');
    await expect(retry).toContainText('Next: 9 Mar 2026, 05:15');
    await expect(schedule(page)).toContainText('UTC+03:00');
    const save = schedule(page).getByRole('button', { name: 'Save' });
    await expect(save).toBeDisabled(); // `on` of the worker is no change

    await retry.getByLabel('Time').fill('');
    await expect(save).toBeDisabled();
    await retry.getByLabel('Time').fill('06:00');
    await expect(retry).not.toContainText('Next:'); // it is for the old time
    await save.click();
    await expect.poll(() => posts.length).toBe(1);
    expect(posts[0]!.body).toEqual({ retry: { every: 'day', time: '06:00' } });
    await retry.getByLabel('How often').selectOption('Never');
    await save.click();
    await expect.poll(() => posts.length).toBe(2);
    expect(posts[1]!.body).toEqual({});
});

test('a job that ends does not undo changes to the schedule', async ({ page }) => {
    await page.goto('/backup');
    const verify = row(page, 'Check stored files');
    await verify.getByLabel('How often').selectOption('Every day');
    const loaded = page.waitForResponse('**/api/v1/backup/schedule');
    const at = '2026-03-04T10:05:00+00:00';
    status = {
        ...IDLE,
        last_job: { id: 1, action: 'verify', result: 'done', finished_at: at },
    };
    await loaded;
    await expect(page.getByTestId('last-job')).toBeVisible();
    await expect(verify.getByLabel('How often')).toHaveValue('day');
});

test('a schedule that was not saved can be sent again', async ({ page }) => {
    await page.goto('/backup');
    const verify = row(page, 'Check stored files');
    await verify.getByLabel('How often').selectOption('Every day');
    const save = schedule(page).getByRole('button', { name: 'Save' });
    refuse = 'not_saved';
    await save.click();
    await expect(page.getByText('The schedule could not be saved.')).toBeVisible();
    await expect(verify.getByLabel('How often')).toHaveValue('day');
    refuse = null;
    await save.click();
    await expect(page.getByText('The schedule was saved.')).toBeVisible();
});

test('without a clear answer the page looks whether the schedule was saved', async ({ page }) => {
    await page.goto('/backup');
    await row(page, 'Check stored files').getByLabel('How often').selectOption('Every day');
    await page.route('**/api/v1/backup/schedule', async (route) => {
        if (route.request().method() === 'GET') return route.continue();
        await route.fetch();
        await route.fulfill({ status: 502, json: { error: 'x' } });
    });
    const save = schedule(page).getByRole('button', { name: 'Save' });
    await save.click();
    await expect(page.getByText('No clear answer. Check the schedule')).toBeVisible();
    await expect(save).toBeDisabled(); // it was
    expect(posts).toHaveLength(1);
});

test('the schedule cannot be changed while the worker does not answer', async ({ page }) => {
    await page.goto('/backup');
    const often = row(page, 'Check stored files').getByLabel('How often');
    await often.selectOption('Every day');
    const save = schedule(page).getByRole('button', { name: 'Save' });
    await expect(save).toBeEnabled();
    let away = true;
    await page.route('**/api/v1/backup', (route) =>
        away ? route.fulfill({ status: 502, json: { error: 'x' } }) : route.continue(),
    );
    await expect(often).toBeDisabled();
    await expect(save).toBeDisabled();
    away = false;
    await expect(save).toBeEnabled();
    await expect(often).toHaveValue('day');
});

test('a late answer does not bring back an old schedule', async ({ page }) => {
    const { promise: released, resolve: release } = Promise.withResolvers<null>();
    let looks = 0;
    await page.route('**/api/v1/backup/schedule', async (route) => {
        if (route.request().method() !== 'GET' || ++looks !== 2) return route.continue();
        await released;
        await route.fulfill({ json: { schedule: {}, next: {}, timezone: 'UTC+03:00' } });
    });
    await page.goto('/backup');
    const often = row(page, 'Check stored files').getByLabel('How often');
    await often.selectOption('Every day');
    const at = '2026-03-04T10:05:00+00:00';
    status = {
        ...IDLE,
        last_job: { id: 1, action: 'verify', result: 'done', finished_at: at },
    };
    await expect.poll(() => looks).toBe(2); // this look is slow
    await schedule(page).getByRole('button', { name: 'Save' }).click();
    await expect.poll(() => posts.length).toBe(1);
    await expect(schedule(page).getByRole('button', { name: 'Save' })).toBeDisabled();
    const late = page.waitForResponse('**/api/v1/backup/schedule');
    release(null);
    await late;
    await page.waitForTimeout(300);
    await expect(often).toHaveValue('day');
});

test('an older worker has no schedule', async ({ page }) => {
    planned = null;
    const answer = page.waitForResponse('**/api/v1/backup/schedule');
    await page.goto('/backup');
    expect((await answer).status()).toBe(200);
    await expect(page.getByText('Nothing has run yet.')).toBeVisible();
    await expect(schedule(page)).toHaveCount(0);
});

test('the schedule fits on a small phone', async ({ page }) => {
    const rule = { every: 'week', on: 3, time: '05:15' };
    const next = '2026-12-30T05:15:00+03:00';
    planned = {
        schedule: { retry: rule, verify: rule },
        next: { retry: next, verify: next },
        timezone: 'America/Argentina/Buenos_Aires',
    };
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto('/backup');
    await expect(schedule(page)).toContainText('Next:');
    const wide = await schedule(page).evaluate((group) =>
        [group, ...group.querySelectorAll('*')]
            .filter((e) => e.getBoundingClientRect().right > innerWidth)
            .map((e) => e.outerHTML.slice(0, 120)),
    );
    expect(wide).toEqual([]);
});

test('an estimate is forgotten after an import that nobody saw', async ({ page }) => {
    await page.goto('/backup');
    plans = [...TWO_PLANS];
    await page.getByRole('button', { name: 'Estimate' }).click();
    await expect(page.getByTestId('estimate')).toContainText('5 files');
    status = { ...IDLE, imports: 1 }; // it began and ended between two looks
    await expect(page.getByTestId('estimate')).toHaveCount(0);
});

test('an estimate is forgotten as soon as a job is accepted', async ({ page }) => {
    await page.goto('/backup');
    plans = [...TWO_PLANS];
    await page.getByRole('button', { name: 'Estimate' }).click();
    await expect(page.getByTestId('estimate')).toContainText('5 files');
    status = { ...IDLE, job: { id: 5, action: 'fetch' } };
    await expect(heading(page, 'Starting soon')).toBeVisible();
    await expect(page.getByTestId('estimate')).toHaveCount(0);
});

test('after a chat is removed the focus goes to its neighbour', async ({ page }) => {
    await page.goto('/backup');
    for (const name of ['Alice Example', 'Поход в горы', 'Sample Shop']) await choose(page, name);
    const buttons = page.getByRole('button', { name: /^Remove / });
    await expect(buttons).toHaveCount(3);
    const names = await buttons.evaluateAll((all) => all.map((b) => b.getAttribute('aria-label')!));
    const button = (i: number) => page.getByRole('button', { name: names[i]!, exact: true });
    await button(1).focus();
    await page.keyboard.press('Enter');
    await expect(button(2)).toBeFocused();
    await page.keyboard.press('Enter'); // the last one: now the one before it
    await expect(button(0)).toBeFocused();
});

test('Escape in the list of chats keeps the focus when a job has begun', async ({ page }) => {
    await page.goto('/backup');
    await page.getByRole('button', { name: /^Chats:/ }).click();
    await expect(page.getByPlaceholder('Find a chat').last()).toBeFocused();
    status = FETCHING;
    await expect(heading(page, 'Downloading from VK')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(card(page)).toBeFocused();
});

/** From a file: a large buffer takes Playwright seconds to hand over. */
function largeArchive(): string {
    const path = test.info().outputPath('Large.zip');
    writeFileSync(path, archive(40_000_000).buffer);
    return path;
}

test('asks before an upload is lost by going to another page', async ({ page }) => {
    standStill = true;
    await page.goto('/backup');
    await page.getByLabel('Archive to upload').setInputFiles(largeArchive());
    await expect.poll(() => uploads[0]?.bytes ?? 0).toBeGreaterThan(0);
    const questions: string[] = [];
    let leave = false;
    page.on('dialog', (dialog) => {
        questions.push(dialog.message());
        return leave ? dialog.accept() : dialog.dismiss();
    });
    const about = page.getByRole('link', { name: 'About' });
    await about.click();
    await expect.poll(() => questions.length).toBe(1);
    expect(questions[0]).toContain('upload');
    await expect(page).toHaveURL(/\/backup$/);
    await expect(page.getByRole('progressbar', { name: 'Uploading' })).toBeVisible();
    leave = true;
    const ended = page.waitForEvent('requestfailed', (r) => r.url().endsWith('/upload'));
    await about.click();
    await expect(page).toHaveURL(/\/about$/);
    await ended; // it does not go on unseen
    expect(questions).toHaveLength(2);
});

test('the focus stays with the upload after Cancel', async ({ page }) => {
    standStill = true;
    await page.goto('/backup');
    await page.getByLabel('Archive to upload').setInputFiles(largeArchive());
    await expect.poll(() => uploads[0]?.bytes ?? 0).toBeGreaterThan(0);
    await page.getByRole('button', { name: 'Cancel the upload' }).focus();
    await page.keyboard.press('Enter');
    await expect(page.getByText('The upload was cancelled.')).toBeVisible();
    await expect(page.getByRole('group', { name: 'Upload an archive' })).toBeFocused();
});

test('an archive that has arrived cannot be cancelled any more', async ({ page }) => {
    uploadDelay = 1500;
    await page.goto('/backup');
    await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
    await expect(page.getByText('The worker checks the archive.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Cancel the upload' })).toHaveCount(0);
    await expect(page.getByText('The archive was uploaded.')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Upload an archive' })).toBeVisible();
});

test('an upload that the site refuses is not called a passing problem', async ({ page }) => {
    await page.goto('/backup');
    await page.route('**/api/v1/backup/upload', (route) =>
        route.fulfill({ status: 403, json: { error: 'x' } }),
    );
    await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
    await expect(page.getByText('The site refused this.')).toBeVisible();
});

test('no message about an estimate that is no longer wanted', async ({ page }) => {
    await page.goto('/backup');
    const { promise: released, resolve: release } = Promise.withResolvers<null>();
    await page.route('**/api/v1/backup/plan', async (route) => {
        await released;
        await route.fulfill({ status: 409, json: { error: 'plan_failed' } });
    });
    await page.getByRole('button', { name: 'Estimate' }).click();
    await page.getByLabel('Photos').check();
    release(null);
    await expect(page.getByRole('button', { name: 'Estimate', exact: true })).toBeVisible();
    await page.waitForTimeout(300);
    // Not `toHaveCount`: that waits, and the message goes away by itself.
    expect(await page.getByText('The estimate did not work.').count()).toBe(0);
});

test('a long list of chosen chats scrolls', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 640 });
    await page.goto('/backup');
    const names = ['Alice Example', 'Поход в горы', 'Sample Shop', 'Saved Messages', 'Борис'];
    for (const name of names) await choose(page, name);
    const buttons = page.getByRole('button', { name: /^Remove / });
    await expect(buttons).toHaveCount(names.length);
    const list = buttons.first().locator('xpath=../..');
    const [height, content] = await list.evaluate((e) => {
        for (const chip of e.children)
            chip.firstElementChild!.textContent = 'A very long name of a chat '.repeat(5);
        return [e.clientHeight, e.scrollHeight];
    });
    expect(height).toBeLessThanOrEqual(240);
    expect(content).toBeGreaterThan(height!);
});

test('Escape in the list of chats goes back to its button', async ({ page }) => {
    await page.goto('/backup');
    const picker = page.getByRole('button', { name: /^Chats:/ });
    await picker.click();
    await expect(page.getByPlaceholder('Find a chat').last()).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(picker).toBeFocused();
});

test('without an upload the page can be left at once', async ({ page }) => {
    await page.goto('/backup');
    let asked = false;
    page.on('dialog', (dialog) => {
        asked = true;
        return dialog.accept();
    });
    await page.getByRole('link', { name: 'About' }).click();
    await expect(page).toHaveURL(/\/about$/);
    expect(asked).toBe(false);
});

test('shows the progress, and keeps the focus when Cancel goes away', async ({ page }) => {
    [standStill, uploadDelay] = [true, 1500];
    await page.goto('/backup');
    await page.getByLabel('Archive to upload').setInputFiles(largeArchive());
    const bar = page.getByRole('progressbar', { name: 'Uploading' });
    await expect(bar).toHaveAttribute('aria-valuenow', /^[1-9]/);
    await page.getByRole('button', { name: 'Cancel the upload' }).focus();
    goOn();
    await expect(page.getByText('The worker checks the archive.')).toBeVisible();
    await expect(page.getByRole('group', { name: 'Upload an archive' })).toBeFocused();
    await expect(page.getByText('The archive was uploaded.')).toBeVisible();

    standStill = true; // the next upload begins from the start
    await page.getByLabel('Archive to upload').setInputFiles(largeArchive());
    await expect(page.getByRole('button', { name: 'Cancel the upload' })).toBeVisible();
});

test('a second file does not disturb a running upload', async ({ page }) => {
    standStill = true;
    await page.goto('/backup');
    const input = page.getByLabel('Archive to upload');
    await input.setInputFiles(largeArchive());
    await expect.poll(() => uploads[0]?.bytes ?? 0).toBeGreaterThan(0);
    await input.setInputFiles(archive(1000));
    await page.waitForTimeout(500);
    expect(uploads).toHaveLength(1);
});

test('a proxy that refuses a large archive is understood', async ({ page }) => {
    await page.goto('/backup');
    await page.route('**/api/v1/backup/upload', (route) =>
        route.fulfill({ status: 413, contentType: 'text/html', body: '<h1>Too large</h1>' }),
    );
    await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
    await expect(page.getByText('This archive is larger than allowed.')).toBeVisible();
});

test('looks at the worker right after an upload', async ({ page }) => {
    await page.goto('/backup');
    await expect(heading(page, 'Nothing is running')).toBeVisible();
    // A hidden page does not ask by itself.
    await page.evaluate(() => Object.defineProperty(document, 'hidden', { get: () => true }));
    await page.waitForTimeout(2500);
    status = { ...IDLE, state: 'importing' };
    await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
    await expect(heading(page, 'Importing an archive')).toBeVisible();
});

const SCHEDULE = '**/api/v1/backup/schedule';
const saveButton = (page: Page) => schedule(page).getByRole('button', { name: 'Save' });

test('an old tab does not overwrite a schedule from elsewhere', async ({ page }) => {
    await page.goto('/backup');
    const verify = row(page, 'Check stored files').getByLabel('How often');
    const retry = row(page, 'Try failed files again').getByLabel('How often');
    await verify.selectOption('Every day');
    planned!.schedule = { retry: { every: 'week', on: 3, time: '05:15' } };
    await saveButton(page).click();
    await expect(page.getByText('The schedule was changed elsewhere.')).toBeVisible();
    expect(posts).toEqual([]);
    await expect(retry).toHaveValue('week');
    await expect(verify).toHaveValue('day');
    await saveButton(page).click();
    await expect.poll(() => posts.length).toBe(1);
    expect(posts[0]!.body).toEqual({
        retry: { every: 'week', on: 3, time: '05:15' },
        verify: { every: 'day', time: '03:00' },
    });
});

test('a change between the look and the save is not overwritten', async ({ page }) => {
    planned!.version = 'v1';
    await page.goto('/backup');
    await often(page).selectOption('Every day');
    let late = true;
    await page.route(SCHEDULE, async (route) => {
        if (route.request().method() === 'POST' && late) {
            late = false;
            planned = { ...planned!, schedule: WEEKLY, version: 'v2' };
        }
        await route.continue();
    });
    await saveButton(page).click();
    await expect(page.getByText('The schedule was changed elsewhere.')).toBeVisible();
    await expect(
        row(page, 'Check stored files').getByText('Saved elsewhere: Every week'),
    ).toBeVisible();
    expect(planned!.schedule).toEqual(WEEKLY);
    await saveButton(page).click();
    await expect(page.getByText('The schedule was saved.')).toBeVisible();
    expect(posts.at(-1)!.body).toEqual({
        schedule: { verify: { every: 'day', time: '03:00' } },
        version: 'v2',
    });
});

test('says that the settings file is read-only', async ({ page }) => {
    await page.goto('/backup');
    await often(page).selectOption('Every day');
    refuse = 'read_only';
    await saveButton(page).click();
    await expect(page.getByText('cannot write to the settings file')).toBeVisible();
});

test('a job that was turned off elsewhere stays off', async ({ page }) => {
    planned!.schedule = { retry: { every: 'day', on: 0, time: '05:15' } };
    await page.goto('/backup');
    const retry = row(page, 'Try failed files again').getByLabel('How often');
    await expect(retry).toHaveValue('day');
    await row(page, 'Check stored files').getByLabel('How often').selectOption('Every day');
    planned!.schedule = {};
    status = { ...IDLE, imports: 1 }; // the page loads the schedule again
    await expect(retry).toHaveValue('never');
    await saveButton(page).click();
    await expect.poll(() => posts.length).toBe(1);
    expect(posts[0]!.body).toEqual({ verify: { every: 'day', time: '03:00' } });
});

test('nothing is saved if the schedule cannot be checked first', async ({ page }) => {
    await page.goto('/backup');
    await row(page, 'Check stored files').getByLabel('How often').selectOption('Every day');
    await page.route(SCHEDULE, (route) =>
        route.request().method() === 'GET'
            ? route.fulfill({ status: 502, json: { error: 'x' } })
            : route.continue(),
    );
    await saveButton(page).click();
    await expect(page.getByText('nothing was saved')).toBeVisible();
    expect(posts).toEqual([]);
    await expect(saveButton(page)).toBeEnabled();
});

test('a failed look after saving is repeated', async ({ page }) => {
    await page.goto('/backup');
    await row(page, 'Check stored files').getByLabel('How often').selectOption('Every day');
    let failed = false;
    await page.route(SCHEDULE, (route) => {
        if (route.request().method() !== 'GET' || !posts.length || failed) return route.continue();
        failed = true;
        return route.fulfill({ status: 502, json: { error: 'x' } });
    });
    await saveButton(page).click();
    await expect(page.getByText('The schedule was saved.')).toBeVisible();
    await expect.poll(() => failed).toBe(true);
    await expect(saveButton(page)).toBeDisabled();
});

test('a schedule that does not come holds up nothing else', async ({ page }) => {
    await page.goto('/backup');
    await expect(schedule(page)).toBeVisible();
    await page.route(SCHEDULE, () => {}); // never answered
    status = FETCHING;
    await expect(heading(page, 'Downloading from VK')).toBeVisible();
    status = IDLE;
    await expect(heading(page, 'Nothing is running')).toBeVisible();
});

test('a next time that has passed is replaced', async ({ page }) => {
    await page.clock.install({ time: new Date('2026-03-09T02:00:00Z') });
    planned = {
        schedule: { verify: { every: 'day', on: 0, time: '05:15' } },
        next: { verify: '2026-03-09T05:15:00+03:00' },
        timezone: 'UTC+03:00',
    };
    await page.goto('/backup');
    await expect(schedule(page)).toContainText('Next: 9 Mar 2026');
    planned = { ...planned, next: { verify: '2026-03-10T05:15:00+03:00' } };
    await page.clock.fastForward('20:00');
    await expect(schedule(page)).toContainText('Next: 10 Mar 2026');
});

/** Counts how often the page asks for the schedule. */
function countLooks(page: Page): () => number {
    let looks = 0;
    page.on('request', (r) => {
        if (r.url().endsWith('/backup/schedule') && r.method() === 'GET') looks++;
    });
    return () => looks;
}

test('asks for the schedule only when something has changed', async ({ page }) => {
    const looks = countLooks(page);
    await page.goto('/backup');
    await expect(schedule(page)).toBeVisible();
    await page.waitForTimeout(5000);
    expect(looks()).toBe(1);
});

test('asks less and less often for a schedule that cannot be read', async ({ page }) => {
    const looks = countLooks(page);
    await page.route(SCHEDULE, (route) => route.fulfill({ status: 502, json: { error: 'x' } }));
    await page.goto('/backup');
    await expect.poll(looks).toBeGreaterThan(1);
    await page.waitForTimeout(7000);
    expect(looks()).toBeLessThanOrEqual(3);
});

test('the schedule cannot be changed while it is being saved', async ({ page }) => {
    await page.goto('/backup');
    const often = row(page, 'Check stored files').getByLabel('How often');
    await often.selectOption('Every day');
    const { promise: released, resolve: release } = Promise.withResolvers<null>();
    await page.route(SCHEDULE, async (route) => {
        if (route.request().method() === 'POST') await released;
        await route.continue();
    });
    await saveButton(page).click();
    await expect(often).toBeDisabled();
    release(null);
    await expect(page.getByText('The schedule was saved.')).toBeVisible();
    await expect(often).toBeEnabled();
});

test('looks at the schedule after a lost connection', async ({ page }) => {
    await page.goto('/backup');
    await row(page, 'Check stored files').getByLabel('How often').selectOption('Every day');
    const looks = countLooks(page);
    await page.route(SCHEDULE, (route) =>
        route.request().method() === 'GET' ? route.continue() : route.abort(),
    );
    await saveButton(page).click();
    await expect(page.getByText('No clear answer. Check the schedule')).toBeVisible();
    await expect.poll(looks).toBe(2); // before and after
    await expect(saveButton(page)).toBeEnabled();
});

test('says when a row that is being changed was changed elsewhere', async ({ page }) => {
    await page.goto('/backup');
    const verify = row(page, 'Check stored files').getByLabel('How often');
    await verify.selectOption('Every day');
    planned!.schedule = { verify: { every: 'week', on: 3, time: '05:15' } };
    status = { ...IDLE, imports: 1 }; // the page loads the schedule again
    await expect(page.getByText('The schedule was changed elsewhere.')).toBeVisible();
    await expect(verify).toHaveValue('day');
    expect(posts).toEqual([]);
});

test('a next time that stays in the past is not asked for at every look', async ({ page }) => {
    planned = {
        schedule: { verify: { every: 'day', on: 0, time: '05:15' } },
        next: { verify: '2020-03-09T05:15:00+03:00' }, // for example a wrong clock
        timezone: 'UTC+03:00',
    };
    const looks = countLooks(page);
    await page.goto('/backup');
    await expect(schedule(page)).toBeVisible();
    await page.waitForTimeout(5000);
    expect(looks()).toBe(1);
});

test('asks for the schedule only once at a time', async ({ page }) => {
    const looks = countLooks(page);
    await page.route(SCHEDULE, () => {}); // never answered
    await page.goto('/backup');
    await expect.poll(looks).toBe(1);
    await page.waitForTimeout(5000);
    expect(looks()).toBe(1);
});

test('does not ask for the schedule while it is being saved', async ({ page }) => {
    const looks = countLooks(page);
    await page.goto('/backup');
    await row(page, 'Check stored files').getByLabel('How often').selectOption('Every day');
    const { promise: released, resolve: release } = Promise.withResolvers<null>();
    await page.route(SCHEDULE, async (route) => {
        if (route.request().method() === 'POST') await released;
        await route.continue();
    });
    await saveButton(page).click();
    await expect.poll(looks).toBe(2); // the check before saving
    status = FETCHING;
    await expect(heading(page, 'Downloading from VK')).toBeVisible();
    await page.waitForTimeout(2500);
    expect(looks()).toBe(2);
    release(null);
    await expect(page.getByText('The schedule was saved.')).toBeVisible();
});

const WEEKLY = { verify: { every: 'week', on: 3, time: '05:15' } };
const often = (page: Page) => row(page, 'Check stored files').getByLabel('How often');

test('a row that was changed in both tabs shows the other value before it is saved', async ({
    page,
}) => {
    await page.goto('/backup');
    await often(page).selectOption('Every day');
    planned!.schedule = WEEKLY;
    await saveButton(page).click();
    const other = row(page, 'Check stored files').getByText('Saved elsewhere:');
    await expect(other).toHaveText('Saved elsewhere: Every week, Wednesday, 05:15');
    await expect(often(page)).toHaveValue('day');
    expect(posts).toEqual([]);
    await saveButton(page).click();
    await expect(page.getByText('The schedule was saved.')).toBeVisible();
    expect(posts).toHaveLength(1);
    expect(await other.count()).toBe(0);
});

test('a change right after saving is shown and not overwritten', async ({ page }) => {
    await page.goto('/backup');
    await often(page).selectOption('Every day');
    await page.route(SCHEDULE, async (route) => {
        if (route.request().method() === 'GET' && posts.length) planned!.schedule = WEEKLY;
        await route.continue();
    });
    await saveButton(page).click();
    await expect(page.getByText('This page shows the new one.')).toBeVisible();
    await expect(often(page)).toHaveValue('week');
    await expect(saveButton(page)).toBeDisabled();
    expect(posts).toHaveLength(1);
});

test('an own change is not taken for one from elsewhere', async ({ page }) => {
    await page.goto('/backup');
    await often(page).selectOption('Every day');
    let refused = 0;
    await page.route(SCHEDULE, (route) => {
        if (route.request().method() !== 'GET' || posts.length !== 1 || refused > 1)
            return route.continue();
        refused++;
        return route.fulfill({ status: 429, json: { error: 'x' } });
    });
    await saveButton(page).click();
    await expect.poll(() => refused).toBe(2);
    await often(page).selectOption('Every month');
    await saveButton(page).click();
    await expect.poll(() => posts.length).toBe(2);
    expect(await page.getByText('changed elsewhere').count()).toBe(0);
});

test('the same change in both tabs needs no second save', async ({ page }) => {
    await page.goto('/backup');
    await often(page).selectOption('Every day');
    planned!.schedule = { verify: { every: 'day', on: 0, time: '03:00' } };
    await saveButton(page).click();
    await expect(page.getByText('This page shows the new one.')).toBeVisible();
    await expect(saveButton(page)).toBeDisabled();
    expect(await page.getByText('save again').count()).toBe(0);
    expect(posts).toEqual([]);
});

test('the focus stays with the schedule when a field goes away', async ({ page }) => {
    planned!.schedule = WEEKLY;
    await page.goto('/backup');
    await row(page, 'Check stored files').getByLabel('Time').focus();
    planned!.schedule = {};
    status = { ...IDLE, imports: 1 }; // the page loads the schedule again
    await expect(often(page)).toHaveValue('never');
    await expect(schedule(page)).toBeFocused();
});

test('a clock that is set back does not stop the look at the schedule', async ({ page }) => {
    await page.clock.install({ time: new Date('2026-03-09T02:00:00Z') });
    let fail = true;
    await page.route(SCHEDULE, (route) =>
        fail ? route.fulfill({ status: 502, json: { error: 'x' } }) : route.continue(),
    );
    const looks = countLooks(page);
    await page.goto('/backup');
    await expect.poll(looks).toBeGreaterThan(0);
    fail = false;
    await page.clock.setSystemTime(new Date('2026-03-06T02:00:00Z'));
    await page.clock.runFor('01:10');
    await expect(schedule(page)).toBeVisible();
});

test('a link to the same page does not ask about the upload', async ({ page }) => {
    standStill = true;
    await page.goto('/backup');
    await page.getByLabel('Archive to upload').setInputFiles(largeArchive());
    await expect.poll(() => uploads[0]?.bytes ?? 0).toBeGreaterThan(0);
    let questions = 0;
    page.on('dialog', (dialog) => {
        questions++;
        return dialog.accept();
    });
    await page
        .getByLabel('Main', { exact: true })
        .getByRole('link', { name: 'Backup', exact: true })
        .click();
    await page.waitForTimeout(300);
    expect(questions).toBe(0);
    await expect(page.getByRole('progressbar', { name: 'Uploading' })).toBeVisible();
});

test('an archive that has arrived survives going to another page', async ({ page }) => {
    uploadDelay = 1500;
    await page.goto('/backup');
    await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
    await expect(page.getByText('The worker checks the archive.')).toBeVisible();
    let questions = 0;
    page.on('dialog', (dialog) => {
        questions++;
        return dialog.accept();
    });
    await page.getByRole('link', { name: 'About' }).click();
    await expect(page).toHaveURL(/\/about$/);
    await expect(page.getByText('The archive was uploaded.')).toBeVisible();
    expect(questions).toBe(0);
});

test('the focus comes back when the palette is used but the page stays', async ({ page }) => {
    standStill = true;
    await page.goto('/backup');
    await page.getByLabel('Archive to upload').setInputFiles(largeArchive());
    await expect.poll(() => uploads[0]?.bytes ?? 0).toBeGreaterThan(0);
    const cancel = page.getByRole('button', { name: 'Cancel the upload' });
    await cancel.focus();
    page.on('dialog', (dialog) => dialog.dismiss());
    await page.keyboard.press('Control+k');
    await page.keyboard.type('alice');
    await expect(page.getByRole('dialog').getByRole('option')).not.toHaveCount(0);
    await page.keyboard.press('Enter');
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page).toHaveURL(/\/backup$/);
    await expect(cancel).toBeFocused();
});

test('a click into another field with the list of chats open keeps the typing', async ({
    page,
}) => {
    await page.goto('/backup');
    await page.getByRole('button', { name: 'Chats: All' }).click();
    await expect(page.getByRole('option', { name: 'All', exact: true })).toBeVisible();
    const search = page.getByRole('searchbox', { name: 'Find a chat' });
    await search.click();
    await page.keyboard.type('alice');
    await expect(search).toHaveValue('alice');
    await expect(search).toBeFocused();
});

test('an own change alone is not called one from elsewhere', async ({ page }) => {
    planned!.schedule = WEEKLY;
    await page.goto('/backup');
    await often(page).selectOption('Every day');
    await expect(saveButton(page)).toBeEnabled();
    expect(await page.getByText('Saved elsewhere:').count()).toBe(0);
});

test.describe('with a touch screen', () => {
    test.use({ hasTouch: true });

    test('a tap into another field closes the list of chats and goes there', async ({ page }) => {
        await page.goto('/backup');
        await page.getByRole('button', { name: 'Chats: All' }).tap();
        const all = page.getByRole('option', { name: 'All', exact: true });
        await expect(all).toBeVisible();
        const search = page.getByRole('searchbox', { name: 'Find a chat' });
        await search.tap();
        await expect(all).toHaveCount(0);
        await expect(search).toBeFocused();
    });
});

test('the end of the sending does not take the focus from elsewhere', async ({ page }) => {
    standStill = true;
    uploadDelay = 1500;
    await page.goto('/backup');
    await page.getByLabel('Archive to upload').setInputFiles(largeArchive());
    await expect.poll(() => uploads[0]?.bytes ?? 0).toBeGreaterThan(0);
    await often(page).focus();
    goOn();
    await expect(page.getByText('The worker checks the archive.')).toBeVisible();
    await expect(often(page)).toBeFocused();
});

test('an own value is not called one from elsewhere after a lost answer', async ({ page }) => {
    await page.goto('/backup');
    await often(page).selectOption('Every day');
    planned!.schedule = WEEKLY;
    await saveButton(page).click();
    const other = row(page, 'Check stored files').getByText('Saved elsewhere:');
    await expect(other).toBeVisible();
    await page.route(SCHEDULE, async (route) => {
        if (route.request().method() === 'GET') return route.continue();
        await route.fetch(); // it arrives, but the answer does not
        await route.abort();
    });
    await saveButton(page).click();
    await expect(page.getByText('No clear answer.')).toBeVisible();
    await expect(saveButton(page)).toBeDisabled();
    await often(page).selectOption('Every month');
    await expect(saveButton(page)).toBeEnabled();
    expect(await other.count()).toBe(0);
});

for (const way of ['leaving the page', 'Cancel'] as const) {
    test(`${way} while the archive is opened sends nothing`, async ({ page }) => {
        await page.addInitScript(() => {
            const read = Blob.prototype.arrayBuffer;
            Blob.prototype.arrayBuffer = async function () {
                await new Promise((resolve) => setTimeout(resolve, 1500));
                return read.call(this);
            };
        });
        page.on('dialog', (dialog) => dialog.accept());
        await page.goto('/backup');
        await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
        if (way === 'Cancel') await page.getByRole('button', { name: 'Cancel the upload' }).click();
        else await page.getByRole('link', { name: 'About' }).click();
        await expect(page.getByText('The upload was cancelled.')).toBeVisible();
        expect(uploads).toEqual([]);
        if (way !== 'Cancel') return;
        // The next one is not cancelled too.
        await page.getByLabel('Archive to upload').setInputFiles(archive(1000));
        await expect(page.getByText('The archive was uploaded.')).toBeVisible();
        expect(uploads).toHaveLength(1);
        // Nobody asks any more what kind of file it was.
        const buffer = Buffer.from('not an archive');
        const file = { name: 'a.zip', mimeType: 'application/zip', buffer };
        await page.getByLabel('Archive to upload').setInputFiles(file);
        await page.getByRole('button', { name: 'Cancel the upload' }).click();
        await expect(page.getByRole('button', { name: 'Cancel the upload' })).toHaveCount(0);
        expect(await page.getByText('not a ZIP').count()).toBe(0);
        expect(uploads).toHaveLength(1);
    });
}

test('a click into the search of the list itself leaves it open', async ({ page }) => {
    await page.goto('/backup');
    await page.getByRole('button', { name: 'Chats: All' }).click();
    const all = page.getByRole('option', { name: 'All', exact: true });
    await expect(all).toBeVisible();
    await page.locator('[data-popover-content] input').click();
    await page.waitForTimeout(300);
    await expect(all).toBeVisible();
});

const saveSettings = (page: Page) => page.getByRole('button', { name: 'Save', exact: true });

test('settings: sends only what was changed', async ({ page }) => {
    await page.goto('/backup');
    await page.getByRole('link', { name: 'Settings', exact: true }).click();
    await expect(saveSettings(page)).toBeDisabled();
    await page.getByLabel('Pause between requests').fill('2,5');
    await page.getByLabel('Photos').check();
    await page.getByLabel('Only these chats').fill('Fam*\n7\n 12 \n');
    await page.getByLabel('Show copies with added details').uncheck();
    await saveSettings(page).click();
    await expect(page.getByText('The settings were saved.')).toBeVisible();
    expect(posts).toEqual([
        {
            path: '/settings',
            body: {
                version: 'v1',
                values: {
                    'scope.attachment_types': ['photo'],
                    'scope.include_chats': ['Fam*', 7, 12],
                    'fetch.interval_s': 2.5,
                    'viewer.prefer_enriched': false,
                },
            },
        },
    ]);
    await expect(saveSettings(page)).toBeDisabled();
});

test('settings: an empty field brings back the default', async ({ page }) => {
    await page.goto('/backup/settings');
    await page.getByLabel('Pause between requests').fill('');
    await saveSettings(page).click();
    await expect.poll(() => posts).toHaveLength(1);
    expect(posts[0]!.body).toEqual({ version: 'v1', values: { 'fetch.interval_s': null } });
});

test('settings: a value from a variable is locked', async ({ page }) => {
    await page.goto('/backup/settings');
    await expect(page.getByLabel('Time zone of this site')).toBeDisabled();
    await expect(page.getByText('VKBACKUP_VIEWER_TIMEZONE')).toBeVisible();
});

test('settings: says why something was refused, and keeps it', async ({ page }) => {
    await page.goto('/backup/settings');
    const pause = page.getByLabel('Pause between requests');
    await pause.fill('0');
    refuseSettings = { code: 422, body: { error: 'invalid', detail: 'from 0.5 to 3600' } };
    await saveSettings(page).click();
    await expect(page.getByRole('alert')).toContainText('from 0.5 to 3600');
    await expect(pause).toHaveValue('0');
    await page.getByRole('button', { name: 'Discard changes' }).click();
    await expect(pause).toHaveValue('1');
});

test('settings: keeps what others have changed', async ({ page }) => {
    await page.goto('/backup/settings');
    await page.getByLabel('Pause between requests').fill('3');
    settings = { ...settingsNow(), version: 'v9' };
    settings.settings = settings.settings.map((s) =>
        s.key === 'export.owner_name' ? { ...s, value: 'Olga' } : s,
    );
    refuseSettings = { code: 409, body: { error: 'changed' } };
    await saveSettings(page).click();
    await expect(page.getByRole('alert')).toContainText('changed elsewhere');
    await expect(page.getByLabel('Your name')).toHaveValue('Olga');
    await saveSettings(page).click();
    await expect.poll(() => posts).toHaveLength(2);
    expect(posts[1]!.body).toEqual({ version: 'v9', values: { 'fetch.interval_s': 3 } });
});

test('settings: asks before changes are lost', async ({ page }) => {
    await page.goto('/backup/settings');
    await page.getByLabel('Your name').fill('Olga');
    const answers = [false, true];
    const asked: string[] = [];
    page.on('dialog', (dialog) => {
        const leave = answers[asked.length];
        asked.push(dialog.message());
        void (leave ? dialog.accept() : dialog.dismiss());
    });
    const advanced = page.getByRole('link', { name: 'Advanced', exact: true });
    await advanced.click();
    await expect.poll(() => asked).toHaveLength(1);
    expect(asked[0]).toContain('Your changes are not saved.');
    await expect(page).toHaveURL(/\/backup\/settings$/);
    await expect(page.getByLabel('Your name')).toHaveValue('Olga');
    await advanced.click();
    await expect(page.getByLabel('The file vkbackup.toml')).toBeVisible();
    expect(asked).toHaveLength(2);
});

test('settings: the whole file can be changed', async ({ page }) => {
    settings!.text = settings!.text!.replaceAll('\n', '\r\n');
    await page.goto('/backup/settings/advanced');
    const text = page.getByLabel('The file vkbackup.toml');
    await expect(text).toHaveValue('# mine\n[storage]\n#:hidden 1\n');
    await expect(saveSettings(page)).toBeDisabled();
    await text.fill('# ours\n[storage]\n#:hidden 1\n');
    refuseSettings = { code: 422, body: { error: 'protected', detail: 'storage.backend' } };
    await saveSettings(page).click();
    await expect(page.getByRole('alert')).toContainText('storage.backend can only be changed');
    await saveSettings(page).click();
    await expect(page.getByText('The settings were saved.')).toBeVisible();
    expect(posts[1]!.body).toEqual({
        version: 'v1',
        text: '# ours\r\n[storage]\r\n#:hidden 1\r\n',
    });
});

test('settings: an old text never replaces a newer file', async ({ page }) => {
    await page.goto('/backup/settings/advanced');
    const text = page.getByLabel('The file vkbackup.toml');
    await text.fill('# ours\n');
    settings = { ...settingsNow(), version: 'v9' };
    for (const count of [1, 2]) {
        refuseSettings = { code: 409, body: { error: 'changed' } };
        await saveSettings(page).click();
        await expect.poll(() => posts).toHaveLength(count);
        await expect(page.getByRole('alert')).toContainText('reload the page');
        await expect(saveSettings(page)).toBeEnabled();
    }
    expect(posts.map(({ body }) => (body as { version: string }).version)).toEqual(['v1', 'v1']);
    await expect(text).toHaveValue('# ours\n');
});

test('settings: says when they cannot be shown or changed', async ({ page }) => {
    settings = { ...settingsNow(), writable: false, text: null };
    await page.goto('/backup/settings');
    await expect(page.getByLabel('Your name')).toBeDisabled();
    await expect(page.getByText('nothing can be changed here')).toBeVisible();
    await page.goto('/backup/settings/advanced');
    await expect(page.getByText('The text cannot be shown here.')).toBeVisible();
    settings = null;
    await page.goto('/backup/settings');
    await expect(page.getByText('The worker is too old')).toBeVisible();
});

for (const path of ['/backup/settings', '/backup/settings/advanced'])
    test(`${path} fits on a small phone`, async ({ page }) => {
        await page.setViewportSize({ width: 320, height: 640 });
        await page.goto(path);
        await expect(saveSettings(page)).toBeVisible();
        const wide = await page.evaluate(
            () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        expect(wide).toBe(0);
    });

const withValue = (key: string, change: Partial<Setting>) => {
    settings = settingsNow();
    settings.settings = settings.settings.map((s) => (s.key === key ? { ...s, ...change } : s));
};

test('settings: a list that nobody touched is not sent', async ({ page }) => {
    withValue('scope.include_chats', { value: ['123', 123, 'Fam '] });
    await page.goto('/backup/settings');
    await expect(page.getByLabel('Only these chats')).toHaveValue('123\n123\nFam ');
    await expect(saveSettings(page)).toBeDisabled();
    await page.getByLabel('Your name').fill('Olga');
    await saveSettings(page).click();
    await expect.poll(() => posts).toHaveLength(1);
    expect(posts[0]!.body).toEqual({ version: 'v1', values: { 'export.owner_name': 'Olga' } });
});

test('settings: a hidden value is locked, and the page says so', async ({ page }) => {
    withValue('scope.include_chats', { value: null, hidden: true, source: 'file' });
    await page.goto('/backup/settings');
    await expect(page.getByLabel('Only these chats')).toBeDisabled();
    await expect(page.getByText('may contain a password')).toBeVisible();
});

test('settings: shows what somebody else has saved in the same field', async ({ page }) => {
    await page.goto('/backup/settings');
    await page.getByLabel('Your name').fill('Mine');
    withValue('export.owner_name', { value: 'Theirs' });
    settings!.version = 'v9';
    refuseSettings = { code: 409, body: { error: 'changed' } };
    await saveSettings(page).click();
    await expect(page.getByText('Saved elsewhere: Theirs')).toBeVisible();
    await expect(page.getByLabel('Your name')).toHaveValue('Mine');
});

test('settings: mixed line ends are not all changed', async ({ page }) => {
    settings!.text = '# a\r\n# b\n';
    await page.goto('/backup/settings/advanced');
    await page.getByLabel('The file vkbackup.toml').fill('# a\n# b\n# c\n');
    await saveSettings(page).click();
    await expect.poll(() => posts).toHaveLength(1);
    expect(posts[0]!.body).toEqual({ version: 'v1', text: '# a\n# b\n# c\n' });
});

test('settings: a draft never replaces a value that has become hidden', async ({ page }) => {
    await page.goto('/backup/settings');
    const chats = page.getByLabel('Only these chats');
    await chats.fill('Work');
    await page.getByLabel('Your name').fill('Mine');
    withValue('scope.include_chats', { value: null, hidden: true, source: 'file' });
    settings!.version = 'v9';
    refuseSettings = { code: 409, body: { error: 'changed' } };
    await saveSettings(page).click();
    await expect(chats).toBeDisabled();
    await expect(chats).toHaveValue('');
    await expect(page.getByText('Saved elsewhere')).toHaveCount(0);
    await saveSettings(page).click();
    await expect.poll(() => posts).toHaveLength(2);
    expect(posts[1]!.body).toEqual({ version: 'v9', values: { 'export.owner_name': 'Mine' } });
});

test('settings: forgets what was saved elsewhere before', async ({ page }) => {
    await page.goto('/backup/settings');
    const name = page.getByLabel('Your name');
    await name.fill('Mine');
    await page.getByLabel('Pause between requests').fill('3');
    for (const value of ['Mine', 'Third']) {
        withValue('export.owner_name', { value });
        settings!.version = value;
        refuseSettings = { code: 409, body: { error: 'changed' } };
        await saveSettings(page).click();
        await expect(page.getByRole('alert')).toContainText('changed elsewhere');
        await expect(name).toHaveValue(value);
    }
    await name.fill('Fourth');
    await expect(page.getByText('Saved elsewhere')).toHaveCount(0);
});

test('settings: a number that is not clear is not sent', async ({ page }) => {
    await page.goto('/backup/settings');
    const pause = page.getByLabel('Pause between requests');
    for (const text of ['1,000', '1e3', 'abc']) {
        await pause.fill(text);
        await saveSettings(page).click();
        await expect(page.getByRole('alert')).toContainText('Write a number such as 1.5');
        await expect(pause).toHaveValue(text);
    }
    expect(posts).toEqual([]);
});
