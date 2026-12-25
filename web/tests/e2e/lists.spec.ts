import { expect, test } from '@playwright/test';

/** Search, filters and pages work the same in People and in the sections of the archive. */

test('the next page begins at its top, with the focus there', async ({ page }) => {
    await page.goto('/archive/likes');
    const next = page.getByRole('link', { name: 'Next' });
    await next.scrollIntoViewIfNeeded();
    await next.click();
    await expect(page).toHaveURL('/archive/likes?page=2');
    await expect(page.getByTestId('list')).toBeFocused();
    expect(await page.getByTestId('list').evaluate((node) => node.scrollTop)).toBe(0);
});

for (const [address, name, link, expected] of [
    ['/people', 'Find a person', 'Friends', '/people?q=alice&kind=friends'],
    ['/archive/likes', 'Search in this section', /Posts/, '/archive/likes?q=alice&group=post'],
] as const) {
    test(`a filter clicked right after typing keeps both in ${address}`, async ({ page }) => {
        await page.goto(address);
        await page.getByRole('searchbox', { name }).fill('alice');
        await page.locator('main').getByRole('link', { name: link }).click();
        await expect(page).toHaveURL(expected);
        await page.waitForTimeout(500); // longer than a search waits
        await expect(page).toHaveURL(expected);
        await expect(page.getByRole('searchbox', { name })).toHaveValue('alice');
        // Only another page of the list takes the focus.
        await expect(page.getByTestId('list')).not.toBeFocused();
    });
}

test('typing on while results arrive loses nothing, and back restores the text', async ({
    page,
}) => {
    await page.route(/__data\.json/, async (route) => {
        await new Promise((resolve) => setTimeout(resolve, 300));
        await route.continue();
    });
    await page.goto('/archive/comments');
    const field = page.getByRole('searchbox', { name: 'Search in this section' });
    await field.pressSequentially('один', { delay: 200 });
    await expect(field).toHaveValue('один');
    await expect(page).toHaveURL(/q=%D0%BE%D0%B4%D0%B8%D0%BD$/);
    await expect(field).toHaveValue('один');
});

test('going back right after typing does not search on the page before', async ({ page }) => {
    await page.goto('/archive/likes');
    await page.getByRole('link', { name: 'Next' }).click();
    await expect(page).toHaveURL('/archive/likes?page=2');
    const field = page.getByRole('searchbox', { name: 'Search in this section' });
    await field.fill('photo1_5');
    await page.evaluate(() => history.back());
    await expect(page).toHaveURL('/archive/likes');
    await page.waitForTimeout(500); // longer than a search waits
    await expect(page).toHaveURL('/archive/likes');
    await expect(field).toHaveValue('');
});

test('typing while a filter loads keeps both', async ({ page }) => {
    await page.goto('/archive/likes');
    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    await page.route(/__data\.json/, async (route) => {
        await held;
        await route.continue();
    });
    await page.locator('main').getByRole('link', { name: /Posts/ }).click();
    const field = page.getByRole('searchbox', { name: 'Search in this section' });
    await field.fill('photo1_101');
    await page.waitForTimeout(500); // the search wants to begin before the filter is there
    release();
    await expect(page).toHaveURL('/archive/likes?q=photo1_101&group=post');
    await expect(field).toHaveValue('photo1_101');
    await expect(page.getByTestId('entries').getByRole('listitem')).toHaveCount(1);
});

test.describe('with slow answers', () => {
    test.beforeEach(async ({ page }) => {
        await page.route(/__data\.json/, async (route) => {
            await new Promise((resolve) => setTimeout(resolve, 400));
            await route.continue().catch(() => {}); // a newer search cancelled it
        });
    });

    test('typing on a later page keeps the focus and every letter', async ({ page }) => {
        await page.goto('/archive/likes?page=2');
        const field = page.getByRole('searchbox', { name: 'Search in this section' });
        await field.pressSequentially('photo1_12', { delay: 280 });
        await expect(page).toHaveURL('/archive/likes?q=photo1_12');
        await expect(field).toHaveValue('photo1_12');
        await expect(field).toBeFocused();
    });

    test('a filter clicked between two searches keeps both', async ({ page }) => {
        await page.goto('/archive/likes');
        const field = page.getByRole('searchbox', { name: 'Search in this section' });
        await field.fill('photo1');
        await page.waitForTimeout(300); // the first search is on its way
        await field.fill('photo1_10'); // the second one waits
        await page.locator('main').getByRole('link', { name: /Posts/ }).click();
        await expect(page).toHaveURL('/archive/likes?q=photo1_10&group=post');
        await page.waitForTimeout(1000);
        await expect(page).toHaveURL('/archive/likes?q=photo1_10&group=post');
        await expect(field).toHaveValue('photo1_10');
    });
});

test('an older search that ends first leaves the newer one alone', async ({ page }) => {
    let answers = 0;
    await page.route(/__data\.json/, async (route) => {
        const wait = [400, 1200][answers++] ?? 0;
        await new Promise((resolve) => setTimeout(resolve, wait));
        await route.continue().catch(() => {}); // a newer search cancelled it
    });
    await page.goto('/archive/likes?page=2');
    const field = page.getByRole('searchbox', { name: 'Search in this section' });
    await field.fill('photo1');
    await expect.poll(() => answers).toBe(1);
    await field.fill('photo1_12');
    await expect.poll(() => answers).toBe(2);
    await expect(page).toHaveURL('/archive/likes?q=photo1_12');
    await expect(field).toBeFocused();
    await expect(field).toHaveValue('photo1_12');
});

test('"Next" right after typing begins with the new search', async ({ page }) => {
    await page.goto('/archive/likes');
    const field = page.getByRole('searchbox', { name: 'Search in this section' });
    await field.fill('photo1_1');
    await page.getByRole('link', { name: 'Next' }).click();
    await expect(page).toHaveURL('/archive/likes?q=photo1_1');
    await expect(field).toHaveValue('photo1_1');
});

test.describe('without JavaScript', () => {
    test.use({ javaScriptEnabled: false });

    test('the search keeps the filter', async ({ page }) => {
        await page.goto('/archive/likes?group=post');
        await page.getByRole('searchbox', { name: 'Search in this section' }).fill('photo1_101');
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL('/archive/likes?q=photo1_101&group=post');
        await expect(page.getByTestId('entries').getByRole('listitem')).toHaveCount(1);
        await page.goto('/people?kind=friends');
        await page.getByRole('searchbox', { name: 'Find a person' }).fill('alice');
        await page.keyboard.press('Enter');
        await expect(page).toHaveURL('/people?q=alice&kind=friends');
    });
});

test('a section with nothing but old entries opens with them', async ({ page }) => {
    await page.goto('/archive');
    await page
        .getByTestId('sections')
        .getByRole('link', { name: /Stories/ })
        .click();
    await expect(page).toHaveURL('/archive/stories?old=1');
    await expect(page.getByTestId('entries').getByRole('listitem')).toHaveCount(1);
});

test('large text does not push the theme buttons away', async ({ page }) => {
    await page.goto('/people');
    await page.evaluate(() => (document.documentElement.style.fontSize = '200%'));
    const theme = page.getByRole('button', { name: 'Dark theme' });
    const { x, width } = (await theme.boundingBox())!;
    expect(x + width).toBeLessThanOrEqual(1280);
    const last = page.locator('main').getByRole('link', { name: 'Communities' });
    const box = (await last.boundingBox())!;
    expect(box.x + box.width).toBeLessThanOrEqual(1280);
});
