import { expect, test, type Page } from '@playwright/test';

const ALICE = 2002;
const PAGES = [
    '/',
    '/people',
    `/people/${ALICE}`,
    '/archive',
    '/archive/gifts',
    '/archive/profile',
    '/stats',
    '/stats/coverage',
    `/chats/${ALICE}/stats`,
    '/search?q=a',
    '/about',
    '/backup',
];

/** Elements of the page that end beyond the screen, without what scrolls in a box of its own. */
const tooWide = (page: Page) =>
    page.evaluate(
        () =>
            [...document.querySelectorAll('main *')].filter(
                (node) =>
                    !node.closest('.overflow-x-auto, .sr-only, svg') &&
                    node.getBoundingClientRect().right > innerWidth + 0.5,
            ).length,
    );

test.describe('on a wide screen', () => {
    test.use({ viewport: { width: 1920, height: 1080 } });

    for (const [address, list] of [
        ['/people', 'people'],
        ['/archive/gifts', 'entries'],
    ] as const) {
        test(`${address} has several columns`, async ({ page }) => {
            await page.goto(address);
            const items = page.getByTestId(list).locator('> li');
            const left = await items.evaluateAll((all) =>
                all.map((e) => Math.round(e.getBoundingClientRect().left)),
            );
            expect(new Set(left).size).toBe(3);
        });
    }

    test('the content reaches the right side', async ({ page }) => {
        for (const address of ['/archive', '/about', '/backup', '/people', '/stats']) {
            await page.goto(address);
            await expect(page.locator('.page-body')).toBeVisible();
            const free = await page.evaluate(() => {
                const body = document.querySelector('.page-body')!;
                const right = [...body.querySelectorAll('*')].map(
                    (node) => node.getBoundingClientRect().right,
                );
                return innerWidth - Math.max(...right);
            });
            expect(free, address).toBeLessThan(80);
        }
    });

    test('a single month is not a bar as wide as the page', async ({ page }) => {
        await page.goto('/chats/2000000001/stats');
        const chart = page.getByTestId('month-chart');
        await expect(chart).toBeVisible();
        expect((await chart.boundingBox())!.width).toBeLessThan(300);
    });
});

for (const width of [320, 390, 1024, 1366]) {
    test(`nothing is wider than a screen of ${width} px`, async ({ page }) => {
        await page.setViewportSize({ width, height: 800 });
        for (const address of PAGES) {
            await page.goto(address);
            await expect(page.locator('main h1')).toBeAttached();
            await page.evaluate(() => document.fonts.ready);
            await expect.poll(() => tooWide(page), { message: address }).toBe(0);
        }
    });
}
