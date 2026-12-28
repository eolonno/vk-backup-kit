import { expect, test as base, type Page } from '@playwright/test';
import { address, PATHS } from '../playwright.config.ts';

/** Not an error: the browser tells a size that changed during the layout one frame later. */
const LATE_SIZE = 'ResizeObserver loop completed with undelivered notifications.';

/** Fails on script errors, and on requests that leave the demo. */
const test = base.extend<{ problems: string[] }>({
    problems: [
        async ({ page, context }, use) => {
            const problems: string[] = [];
            page.on('pageerror', ({ message }) => {
                if (message !== LATE_SIZE) problems.push(message);
            });
            // Of the context, because in Chromium this includes those of the service worker.
            context.on('request', (request) => {
                const { protocol, hostname } = new URL(request.url());
                if (protocol.startsWith('http') && hostname !== 'localhost')
                    problems.push(request.url());
            });
            await use(problems);
            expect(problems).toEqual([]);
        },
        { auto: true },
    ],
});

interface Chat {
    id: number;
    media: number;
}

const chats = (page: Page) => page.getByTestId('chat-list').getByRole('link');

for (const path of PATHS)
    test.describe(`under ${path}`, () => {
        const root = address(path);

        test('starts, and every page works', async ({ page }) => {
            await page.goto(root);
            await expect(chats(page).first()).toBeVisible();
            await expect(page.getByText('Demo with made-up data')).toBeVisible();
            for (const name of [
                'search',
                'stats',
                'stats/coverage',
                'people',
                'archive',
                'archive/photos',
                'archive/gifts',
                'backup',
                'about',
            ]) {
                const response = await page.goto(root + name);
                expect(response?.status(), name).toBe(200);
                expect(page.url()).toBe(root + name);
                await expect(page.getByRole('main')).not.toBeEmpty();
                // The app has started. If a page is left before, SvelteKit can open it again.
                await expect(page.locator('#svelte-announcer')).toBeAttached();
            }
        });

        test('hard reloads are not taken for a broken start', async ({ page }) => {
            await page.goto(root);
            await expect(chats(page).first()).toBeVisible();
            const start = Date.now();
            for (let count = 1; count <= 6; count++) {
                await page.clock.setFixedTime(start + count * 10_000);
                // Like a hard reload, this gets the start page from the host.
                await page.evaluate(async () => {
                    for (const it of await navigator.serviceWorker.getRegistrations())
                        await it.unregister();
                });
                await page.reload();
                await expect(chats(page).first()).toBeVisible();
            }
        });

        test('gives up when slow starts do not end', async ({ page }) => {
            await page.goto(root);
            await expect(chats(page).first()).toBeVisible();
            // Ten starts, each too slow for the limit of quick ones.
            await page.evaluate(() => {
                const starts = Array.from({ length: 10 }, (_, i) => Date.now() - (i + 1) * 8000);
                sessionStorage.setItem('vkbackup-demo.starts', JSON.stringify(starts));
            });
            await page.evaluate(async () => {
                for (const it of await navigator.serviceWorker.getRegistrations())
                    await it.unregister();
            });
            await page.reload();
            await expect(page.getByText('The demo could not be loaded.')).toBeVisible();
        });

        test('the schedule is saved, but not over a newer one', async ({ page }) => {
            await page.goto(`${root}backup`);
            await expect(page.locator('#svelte-announcer')).toBeAttached();
            const result = await page.evaluate(async (root) => {
                const address = `${root}api/v1/backup/schedule`;
                const read = async () => (await fetch(address)).json();
                const save = async (body: object) => {
                    const headers = { 'Content-Type': 'application/json' };
                    const init = { method: 'POST', headers, body: JSON.stringify(body) };
                    return (await fetch(address, init)).status;
                };
                const { version } = await read();
                const schedule = { verify: { every: 'day', time: '03:00' } };
                const first = await save({ schedule, version });
                const second = await save({ schedule: {}, version });
                return { first, second, after: (await read()).schedule.verify };
            }, root);
            expect(result).toMatchObject({ first: 202, second: 409, after: { every: 'day' } });
        });

        test('the first visit can begin on any page', async ({ page }) => {
            await page.goto(`${root}stats/coverage`);
            await expect(page.getByTestId('feature-coverage')).toBeVisible();
            expect(page.url()).toBe(`${root}stats/coverage`);
        });

        test('a chat with older messages, and its pictures', async ({ page }) => {
            await page.goto(root);
            await chats(page).first().click();
            await expect(page).toHaveURL(/\/chats\/-?\d+$/);
            expect(page.url().startsWith(`${root}chats/`)).toBe(true);
            const conversation = page.getByTestId('conversation');
            await expect(conversation).toHaveAttribute('aria-busy', 'false');
            const day = page.getByTestId('current-day');
            const before = await day.getAttribute('datetime');
            for (let i = 0; i < 12; i++) {
                await conversation.evaluate((box) => (box.scrollTop = 0));
                await page.waitForTimeout(200);
            }
            await expect(day).not.toHaveAttribute('datetime', before!);

            const chat = await page.evaluate(async (root) => {
                const { chats } = await (await fetch(`${root}api/v1/chats`)).json();
                return chats.toSorted((a: Chat, b: Chat) => b.media - a.media)[0].id;
            }, root);
            await page.goto(`${root}chats/${chat}/media?kind=photo`);
            const picture = page.getByTestId('gallery').locator('img').first();
            await expect
                .poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth))
                .toBeGreaterThan(100);
            await page.getByTestId('gallery').locator('a[href*="view="]').first().click();
            const large = page.getByRole('dialog').locator('img').last();
            await expect
                .poll(() => large.evaluate((img: HTMLImageElement) => img.naturalWidth))
                .toBeGreaterThan(500);
        });
    });

const root = address(PATHS[0]);

test('search finds words in both languages', async ({ page }) => {
    for (const word of ['завтра', 'tomorrow']) {
        await page.goto(`${root}search`);
        const field = page.getByRole('searchbox', { name: 'Search messages' });
        await expect(field).toBeFocused(); // the page listens from then on
        await field.fill(word);
        await expect(page.getByTestId('search-hit').first().locator('mark')).toHaveText(
            new RegExp(word, 'i'),
        );
    }
    await page.getByTestId('search-hit').first().click();
    await expect(page.getByTestId('conversation')).toHaveAttribute('aria-busy', 'false');
});

test('several requests at once get their own answers', async ({ page }) => {
    await page.goto(root);
    await expect(chats(page).first()).toBeVisible();
    const pages = await page.evaluate(async (root) => {
        const names = [
            'people',
            'archive/likes',
            'stats/coverage',
            'about',
            'people',
            'search?q=a',
        ];
        const answers = await Promise.all(names.map((name) => fetch(root + name)));
        return Promise.all(
            answers.map(async (answer, i) => {
                const html = await answer.text();
                const links = [...html.matchAll(/<a [^>]*href="([^"]+)"/g)].map(
                    ([, href]) => new URL(href!, root + names[i]).href,
                );
                return links.filter(
                    (href) => href.startsWith(location.origin) && !href.startsWith(root),
                );
            }),
        );
    }, root);
    expect(pages.flat()).toEqual([]);
});

test('videos and voice messages arrive in parts', async ({ page }) => {
    await page.goto(root);
    await expect(chats(page).first()).toBeVisible();
    const parts = await page.evaluate(async (root) => {
        const { chats } = await (await fetch(`${root}api/v1/chats`)).json();
        const found: Record<string, unknown> = {};
        for (const kind of ['video', 'audio'])
            for (const { id } of chats) {
                const list = await (
                    await fetch(`${root}api/v1/chats/${id}/media?kind=${kind}`)
                ).text();
                const sha = /"sha256":"([0-9a-f]{64})"/.exec(list)?.[1];
                if (!sha) continue;
                const response = await fetch(`${root}api/v1/media/${sha}`, {
                    headers: { Range: 'bytes=100-199' },
                });
                const { byteLength } = await response.arrayBuffer();
                found[kind] = [response.status, byteLength];
                break;
            }
        return found;
    }, root);
    expect(parts).toEqual({ video: [206, 100], audio: [206, 100] });
});

test('a job runs, can be stopped, and is remembered', async ({ page }) => {
    await page.goto(`${root}backup`);
    const status = page.getByTestId('backup-status');
    await expect(status).toContainText('Nothing is running');
    await expect(page.getByText('Uploads are turned off in the demo')).toBeVisible();
    await expect(page.locator('input[type=file]')).toHaveCount(0);
    await page.getByRole('button', { name: 'Check stored files' }).click();
    await expect(status).toContainText('Checking the stored files');
    await expect(status.getByRole('progressbar')).toBeVisible();
    await page.reload();
    await expect(status).toContainText('Checking the stored files');
    await status.getByRole('button', { name: 'Stop' }).click();
    await expect(page.getByTestId('last-job')).toContainText('Stopped');
});

test('an estimate asks for the files that are missing', async ({ page }) => {
    await page.goto(`${root}backup`);
    await page.getByRole('button', { name: 'Estimate' }).click();
    await expect(page.getByText('Missing and failed files')).toBeVisible();
});

test('speaks Russian if the browser does, and can be switched', async ({
    browser,
    browserName,
}) => {
    const context = await browser.newContext({ locale: 'ru-RU' });
    const page = await context.newPage();
    await page.goto(`${root}stats`);
    // In Firefox, the language that Playwright sets does not reach service workers.
    if (browserName === 'firefox') await page.getByRole('button', { name: 'Русский' }).click();
    await expect(page.getByRole('heading', { name: 'Статистика' })).toBeVisible();
    await expect(page.getByText('Демо с вымышленными данными')).toBeVisible();
    await page.getByRole('button', { name: 'English' }).click();
    await expect(page.getByRole('heading', { name: 'Statistics' })).toBeVisible();
    await page.reload();
    await expect(page.getByText('Demo with made-up data')).toBeVisible();
    await context.close();
});

test('works without a connection after the first visit', async ({ page, context, browserName }) => {
    test.skip(
        browserName === 'webkit',
        'Playwright cannot take WebKit offline for service workers',
    );
    await page.goto(root);
    await expect(chats(page).first()).toBeVisible();
    await context.setOffline(true);
    await chats(page).nth(1).click();
    await expect(page.getByTestId('conversation')).toHaveAttribute('aria-busy', 'false');
    await context.setOffline(false);
});

test('says why it cannot start without service workers', async ({ page }) => {
    await page.addInitScript(() => {
        delete (Navigator.prototype as { serviceWorker?: unknown }).serviceWorker;
    });
    await page.goto(root);
    await expect(page.getByRole('status')).toContainText('needs service workers');
});
