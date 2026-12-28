import { expect, test as base } from '@playwright/test';
import { PREFIX_URL as ROOT } from '../../playwright.config.ts';

/** The site behind a proxy, under a path that it does not know. */
const test = base.extend<{ outside: string[] }>({
    outside: [
        async ({ page }, use) => {
            const outside: string[] = [];
            page.on('request', (request) => {
                const url = request.url();
                if (url.startsWith('http') && !url.startsWith(`${ROOT}/`)) outside.push(url);
            });
            page.on('pageerror', (error) => outside.push(error.message));
            await use(outside);
            expect(outside).toEqual([]);
        },
        { auto: true },
    ],
});

const PAGES = [
    '/',
    '/search',
    '/search?q=noon',
    '/stats',
    '/stats/coverage',
    '/people',
    '/people/2002',
    '/archive',
    '/archive/likes',
    '/archive/gifts',
    '/archive/photos',
    '/backup',
    '/about',
    '/chats/2002',
    '/chats/2002/media',
    '/chats/2002/media?kind=other',
    '/chats/2002/stats',
    '/chats/2000000001',
];

for (const javaScriptEnabled of [false, true])
    test.describe(javaScriptEnabled ? 'in the browser' : 'from the server', () => {
        test.use({ javaScriptEnabled });
        for (const path of PAGES)
            test(`every address on ${path} stays under the path`, async ({ page }) => {
                await page.goto(ROOT + path, { waitUntil: 'load' });
                const links = page.locator('a[href], img[src], video[src], link[href]');
                await expect(links.first()).toBeAttached();
                const all = await links.evaluateAll((found) =>
                    found.map((item) =>
                        item instanceof SVGAElement
                            ? new URL(item.href.baseVal, item.baseURI).href
                            : (item as HTMLAnchorElement).href || (item as HTMLImageElement).src,
                    ),
                );
                const own = all.filter((url) => new URL(url).origin === new URL(ROOT).origin);
                expect(own.length).toBeGreaterThan(5);
                expect(own.filter((url) => !url.startsWith(`${ROOT}/`))).toEqual([]);
            });
    });

test('chats, pictures and tabs', async ({ page }) => {
    await page.goto(`${ROOT}/`);
    await page.getByTestId('chat-list').getByRole('link', { name: 'Alice Example' }).click();
    await expect(page).toHaveURL(`${ROOT}/chats/2002`);
    await expect(page.getByText('Спасибо!').last()).toBeInViewport();
    const tabs = page.getByRole('navigation', { name: 'Views of this chat' });
    await expect(tabs.locator('[aria-current=page]')).toHaveText('Messages');
    await tabs.getByRole('link', { name: 'Media' }).click();
    await expect(page).toHaveURL(`${ROOT}/chats/2002/media`);
    await expect(tabs.locator('[aria-current=page]')).toHaveText('Media');
    const picture = page.getByTestId('gallery').locator('a[href*="view="]').last();
    await picture.click();
    await expect(page).toHaveURL(/\/my\/backup\/chats\/2002\/media\?view=\d+$/);
    // The address alone opens the picture as well, also from the server.
    await page.reload();
    await expect(page.getByRole('dialog').locator('img').first()).toBeVisible();
});

test('search, lists and the menu', async ({ page }) => {
    await page.goto(`${ROOT}/search`);
    await page.getByRole('searchbox', { name: 'Search messages' }).fill('noon');
    await expect(page).toHaveURL(`${ROOT}/search?q=noon`);
    await page.getByTestId('search-hit').first().click();
    await expect(page).toHaveURL(/\/my\/backup\/chats\/2002\?m=\d+$/);
    await page.goto(`${ROOT}/archive/likes`);
    await page.getByRole('link', { name: 'Next' }).click();
    await expect(page).toHaveURL(`${ROOT}/archive/likes?page=2`);
    await page.keyboard.press('Control+k');
    await page.getByRole('option', { name: 'People' }).click();
    await expect(page).toHaveURL(`${ROOT}/people`);
    await expect(
        page.getByRole('navigation', { name: 'Main' }).locator('[aria-current=page]'),
    ).toHaveText('People');
});
