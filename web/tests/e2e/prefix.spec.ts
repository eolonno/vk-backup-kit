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
    '/nothing-here',
    '/people/nothing/here',
];

for (const javaScriptEnabled of [false, true])
    test.describe(javaScriptEnabled ? 'in the browser' : 'from the server', () => {
        test.use({ javaScriptEnabled });
        for (const path of PAGES)
            test(`every address on ${path} stays under the path`, async ({ page }) => {
                await page.goto(ROOT + path, { waitUntil: 'load' });
                const links = page.locator(
                    'a[href], img[src], video[src], link[href], form[action]',
                );
                await expect(links.first()).toBeAttached();
                const all = await links.evaluateAll((found) =>
                    found.map((item) =>
                        item instanceof SVGAElement
                            ? new URL(item.href.baseVal, item.baseURI).href
                            : item instanceof HTMLFormElement
                              ? item.action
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

test('the search on the start page, and its shortcut', async ({ page }) => {
    await page.goto(`${ROOT}/`);
    await page.getByRole('searchbox', { name: 'Search all messages' }).fill('noon');
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(`${ROOT}/search?q=noon`);
    await expect(page.getByTestId('search-hit').first()).toBeVisible();
    await page.goto(`${ROOT}/chats/2002`);
    await expect(page.getByTestId('conversation')).toHaveAttribute('aria-busy', 'false');
    await page.keyboard.press('/');
    await expect(page).toHaveURL(`${ROOT}/search?chat=2002`);
});

test('from an old day to the newest messages, and a voice message', async ({ page }) => {
    await page.goto(`${ROOT}/chats/2002?date=2020-01-01`);
    await expect(page.getByTestId('conversation')).toHaveAttribute('aria-busy', 'false');
    await page.getByRole('button', { name: 'Latest messages' }).click();
    await expect(page).toHaveURL(`${ROOT}/chats/2002`);
    await expect(page.getByText('Спасибо!').last()).toBeInViewport();
    // Until then the list jumps back to its end, and the message leaves the screen.
    await expect(page.getByTestId('conversation')).toHaveAttribute('aria-busy', 'false');
    const voice = page.getByTestId('voice');
    await voice.scrollIntoViewIfNeeded();
    await expect(voice.getByText('0:03')).toBeVisible();
});

test('leads back from a page that does not exist', async ({ page }) => {
    await page.goto(`${ROOT}/people/nothing/here`);
    await page.getByRole('link', { name: 'Go to the start page' }).click();
    await expect(page).toHaveURL(`${ROOT}/`);
});

/** Two slashes at the beginning of a link mean another host. */
base('a prepared address cannot turn links to another host', async ({ page }) => {
    const { origin, pathname } = new URL(ROOT);
    for (const start of [`//evil.example/..%2f..${pathname}`, `/${pathname}`]) {
        // The proxy resolves such addresses, as nginx does.
        await page.route('**/*', async (route) => {
            const url = route.request().url();
            const inner = url.slice(url.lastIndexOf(pathname));
            if (url.startsWith(`${origin}//`))
                await route.fulfill({ response: await route.fetch({ url: origin + inner }) });
            else await route.continue();
        });
        await page.goto(`${origin}${start}/people`);
        const menu = page.getByRole('navigation', { name: 'Main' }).getByRole('link');
        await expect(page.getByTestId('chat-list').getByRole('link').first()).toBeVisible();
        // Only the browser knows the whole path, so wait until it has taken over.
        await expect(menu.first()).toHaveAttribute('href', /^\//);
        const hosts = await page
            .locator('a[href^="/"]')
            .evaluateAll((all) => all.map((a) => (a as HTMLAnchorElement).host));
        expect([...new Set(hosts)]).toEqual([new URL(ROOT).host]);
        await page.unroute('**/*');
    }
});
