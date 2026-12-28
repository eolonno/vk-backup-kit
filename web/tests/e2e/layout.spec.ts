import { expect, test, type Page } from '@playwright/test';

const ALICE = 2002;
const PAGES = [
    '/',
    '/people',
    `/people/${ALICE}`,
    '/archive',
    '/archive/gifts',
    '/archive/photos',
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

    for (const [address, items, columns] of [
        [`/people/${ALICE}`, '.page-body h2', 2],
        ['/archive', '[data-testid=sections] > li', 3],
        ['/stats', '.page-body h2', 2],
        ['/stats/coverage', '.page-body h2', 2],
        [`/chats/${ALICE}/stats`, '.page-body h2', 2],
        ['/search?q=a', '[data-testid=search-hit]', 2],
        ['/about', '.page-body h2', 2],
        ['/backup', '.page-body h2', 2],
    ] as const) {
        test(`${address} puts ${items} into ${columns} columns`, async ({ page }) => {
            await page.goto(address);
            await expect(page.locator(items).first()).toBeVisible();
            const left = await page
                .locator(items)
                .evaluateAll((all) =>
                    all.map((e) => Math.round(e.getBoundingClientRect().left / 40)),
                );
            expect(new Set(left).size).toBe(columns);
        });
    }

    test('the days of the calendar stay large enough to click', async ({ page }) => {
        for (const address of [`/chats/${ALICE}/stats`, '/stats', '/']) {
            await page.goto(address);
            const day = page.getByTestId('calendar').locator('rect').first();
            await expect(day).toBeVisible();
            expect((await day.boundingBox())!.width, address).toBeGreaterThan(13);
            const label = page.getByTestId('calendar').locator('text').first();
            const size = await label.evaluate((node: SVGTextElement) => {
                return parseFloat(getComputedStyle(node).fontSize) * node.getScreenCTM()!.a;
            });
            expect(size, address).toBeGreaterThan(10);
            expect(size, address).toBeLessThan(15);
        }
    });

    test('photos are tiles in every album, and long texts do not stretch them', async ({
        page,
    }) => {
        await page.goto('/archive/photos');
        const items = page.getByTestId('entries').locator('> li');
        await expect(items).toHaveCount(5);
        const picture = page.getByRole('link', { name: /Open the picture/ }).first();
        expect((await picture.boundingBox())!.width).toBeGreaterThan(150);
        const heights = () =>
            items.evaluateAll((all) => all.map((e) => e.getBoundingClientRect().height));
        // The long title, the one with a hundred letters, and the poem
        await expect(page.getByRole('button', { name: /^Show all/ })).toHaveCount(3);
        expect(Math.max(...(await heights()))).toBeLessThan(420);
        const story = page.getByRole('button', { name: /^Show all: A long story/ });
        await story.focus();
        await page.keyboard.press('Enter');
        const less = page.getByRole('button', { name: /^Show less: A long story/ });
        await expect(less).toBeFocused();
        await expect(page.getByRole('button', { name: /^Show all/ })).toHaveCount(2);
        expect(Math.max(...(await heights()))).toBeGreaterThan(420);
        await page.keyboard.press('Enter');
        await expect(story).toBeFocused();
        expect(Math.max(...(await heights()))).toBeLessThan(420);
        await page.goto('/archive/photos?group=2');
        await expect(items).toHaveCount(1);
        const empty = items.getByTitle('No picture stored');
        expect((await empty.boundingBox())!.width).toBeGreaterThan(150);
    });

    test('only texts that are really cut have a button', async ({ page }) => {
        await page.goto('/archive/photos');
        const mill = page.getByRole('button', { name: /A hundred letters/ });
        await expect(mill).toBeVisible();
        await page.setViewportSize({ width: 320, height: 800 }); // one tile per row, so it fits
        await expect(mill).toBeHidden();
        await expect(page.getByRole('button', { name: /A long story/ })).toBeVisible();
    });

    test('the focus on a shortened link is not cut off', async ({ page }) => {
        await page.goto('/archive/photos');
        const link = page.getByRole('link', { name: /^A hundred letters/ });
        await page.keyboard.press('Tab');
        await link.focus();
        expect(
            await link.evaluate((e) => parseFloat(getComputedStyle(e).outlineOffset)),
        ).toBeLessThan(0);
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

for (const width of [360, 375, 390, 600]) {
    test(`both dates of a search share a row at ${width} px`, async ({ page }) => {
        await page.setViewportSize({ width, height: 800 });
        await page.goto('/search?q=a');
        const since = (await page.getByLabel('Since').boundingBox())!;
        const until = (await page.getByLabel('Until').boundingBox())!;
        expect(until.y).toBe(since.y);
        expect(Math.abs(until.width - since.width)).toBeLessThan(12);
    });
}

test('the dates of a search have room for the year on narrow phones', async ({ page }) => {
    for (const width of [320, 340, 355, 360]) {
        await page.setViewportSize({ width, height: 800 });
        await page.goto('/search?q=a&from=2020-12-28&to=2020-12-29');
        for (const label of ['Since', 'Until']) {
            const box = (await page.getByLabel(label).boundingBox())!;
            expect(box.width, `${label} at ${width} px`).toBeGreaterThanOrEqual(117);
        }
    }
});

test('a long word in a preview does not widen the start page', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 800 });
    await page.goto('/');
    await page
        .locator('.page-body a[href^="/chats/"] .truncate')
        .last()
        .evaluate((node) => (node.textContent = 'x'.repeat(400)));
    expect(await tooWide(page)).toBe(0);
});

test('two columns need enough room, also next to the chat list', async ({ page }) => {
    await page.setViewportSize({ width: 1300, height: 800 });
    for (const address of ['/stats', '/stats/coverage', `/chats/${ALICE}/stats`]) {
        await page.goto(address);
        await expect(page.locator('.page-body h2').first()).toBeVisible();
        const left = await page
            .locator('.page-body h2')
            .evaluateAll((all) => all.map((e) => Math.round(e.getBoundingClientRect().left)));
        expect(new Set(left).size, address).toBe(1);
    }
});

test('the focus on the link back to People is not cut off', async ({ page }) => {
    await page.goto(`/people/${ALICE}`);
    const link = page.locator('main').getByRole('link', { name: 'People', exact: true });
    await page.keyboard.press('Tab');
    await link.focus();
    expect(await link.evaluate((e) => parseFloat(getComputedStyle(e).outlineOffset))).toBeLessThan(
        0,
    );
});

test('small details of the lists', async ({ page }) => {
    await page.goto('/people');
    const alice = page.getByTestId('people').getByRole('link', { name: /Alice Example/ });
    await expect(alice).toContainText(/messages from them, friend\s*·\s*1 Jun 2022/);
    await page.goto('/archive/gifts');
    await expect(page.getByText('Gift without a message').first()).toBeVisible();
    await page.goto('/stats/coverage');
    await page.getByRole('link', { name: 'Download missing files' }).click();
    await expect(page).toHaveURL('/backup');
    const empty = page
        .getByTestId('chat-list')
        .getByRole('link', { name: /Борис Примеров/ })
        .filter({ hasText: 'No messages' });
    await expect(empty).toHaveCount(1);
    expect(await empty.innerText()).not.toMatch(/\b0\b/);
});

test('the bar of a participant is as long as the percentage says', async ({ page }) => {
    await page.goto('/chats/2000000001/stats');
    const people = page.getByTestId('participants').getByRole('listitem');
    await expect(people.first()).toContainText('60');
    const share = await people.first().evaluate((node) => {
        const bar = node.querySelector<HTMLElement>('[style*=width]')!;
        return bar.getBoundingClientRect().width / bar.parentElement!.getBoundingClientRect().width;
    });
    expect(share).toBeCloseTo(0.6, 1);
});
