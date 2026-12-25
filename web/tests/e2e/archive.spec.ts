import { expect, test } from '@playwright/test';

test('the archive leads to its sections', async ({ page }) => {
    await page.goto('/');
    const main = page.getByRole('navigation', { name: 'Main' });
    await main.getByRole('link', { name: 'Archive' }).click();
    await expect(page).toHaveURL('/archive');
    const sections = page.getByTestId('sections');
    await expect(sections.getByRole('link').first()).toContainText('My profile');
    await expect(page.getByText('profile/new-thing.html')).toBeVisible();
    await sections.getByRole('link', { name: /Likes/ }).click();
    await expect(page).toHaveURL('/archive/likes');
    await expect(page.getByTestId('entries').getByRole('listitem')).toHaveCount(60);
});

test('my profile shows its fields, but no contact data', async ({ page }) => {
    await page.goto('/archive/profile');
    await expect(page.getByText('Minsk')).toBeVisible();
    await expect(page.getByText('Contact data, left out on purpose')).toBeVisible();
});

test('a section can be filtered, searched and paged', async ({ page }) => {
    await page.goto('/archive/likes');
    await page.getByRole('link', { name: 'Next' }).click();
    await expect(page).toHaveURL('/archive/likes?page=2');
    await page.getByRole('link', { name: /Posts/ }).click();
    await expect(page).toHaveURL('/archive/likes?group=post');
    await expect(page.getByTestId('entries').getByRole('listitem')).toHaveCount(30);
    await page.getByRole('searchbox', { name: 'Search in this section' }).fill('photo1_101');
    await expect(page.getByTestId('entries').getByRole('listitem')).toHaveCount(1);
    await expect(page).toHaveURL(/group=post/);
});

test('texts are never HTML, and links lead only to web pages', async ({ page }) => {
    await page.goto('/archive/comments');
    await expect(page.getByText('Ещё <i>один</i> комментарий')).toBeVisible();
    expect(await page.getByText('Gone', { exact: true }).count()).toBe(0);
    await page.getByRole('link', { name: /No longer in the newest archive/ }).click();
    await expect(page).toHaveURL('/archive/comments?old=1');
    await expect(page.getByText('Gone', { exact: true })).toBeVisible();
    await page.getByRole('searchbox', { name: 'Search in this section' }).fill('gon');
    await expect(page).toHaveURL('/archive/comments?q=gon&old=1');
    await page.getByRole('link', { name: 'Back to the newest archive' }).click();
    await expect(page).toHaveURL('/archive/comments?q=gon');
    await page.goto('/archive/bookmarks');
    await expect(page.getByText('Odd link')).toBeVisible();
    expect(await page.locator('a[href^="javascript"]').count()).toBe(0);
});

test('a gift leads to its sender, except for the owner', async ({ page }) => {
    await page.goto('/archive/gifts');
    const gifts = page.getByTestId('entries');
    await expect(gifts.getByText('To myself')).toBeVisible();
    expect(await gifts.getByRole('link', { name: 'Olga Owner' }).count()).toBe(0);
    await gifts.getByRole('link', { name: 'Alice Example', exact: true }).click();
    await expect(page).toHaveURL('/people/2002');
});

test('a gift shows its picture once it is stored', async ({ page }) => {
    const foreign: string[] = [];
    page.on('request', (request) => {
        if (
            !request.url().startsWith('http://127.0.0.1') &&
            !request.url().startsWith('http://localhost')
        )
            foreign.push(request.url());
    });
    await page.goto('/archive/gifts');
    const picture = page.getByRole('link', { name: 'Open the picture' });
    await expect(picture).toHaveCount(1);
    await expect
        .poll(() => picture.locator('img').evaluate((img: HTMLImageElement) => img.naturalWidth))
        .toBeGreaterThan(0);
    await expect(picture).toHaveAttribute('href', /^\/api\/v1\/media\/[0-9a-f]{64}$/);
    await expect(page.getByText('1 picture is not downloaded yet')).toBeVisible();
    const names = page.getByTestId('entries').getByText(/Alice Example|Olga Owner/);
    const left = await names.evaluateAll((all) => all.map((e) => e.getBoundingClientRect().left));
    expect(new Set(left.map(Math.round)).size).toBe(1);
    expect(foreign).toEqual([]); // the pictures never come from VK
    await page.goto('/archive/likes');
    expect(await page.getByText('not downloaded yet').count()).toBe(0);
});

test('a picture opens beside the list, under a name of its own', async ({ page }) => {
    await page.goto('/archive/gifts');
    const picture = page.getByRole('link', {
        name: 'Open the picture: Alice Example, 1 Jan 2020',
        exact: true,
    });
    const opened = page.waitForEvent('popup');
    await picture.click();
    await expect((await opened).locator('img')).toBeVisible();
    await expect(page).toHaveURL(/\/archive\/gifts$/);
});

test('the box of a picture is white only behind the picture', async ({ page }) => {
    let answer = () => {};
    const wait = new Promise<void>((resolve) => (answer = resolve));
    await page.route(/\/thumb/, async (route) => {
        await wait;
        await route.continue();
    });
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.goto('/archive/gifts');
    const picture = page.getByRole('link', { name: 'Open the picture' });
    const image = picture.locator('img');
    await expect(image).toHaveCSS('opacity', '0');
    await expect(picture).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
    answer();
    await expect(image).toHaveCSS('opacity', '1');
    await expect(image).toHaveCSS('background-color', 'rgb(255, 255, 255)');
});

test('large text fits next to a picture on a small screen', async ({ page }) => {
    await page.setViewportSize({ width: 320, height: 700 });
    await page.goto('/archive/gifts');
    await page.evaluate(() => (document.documentElement.style.fontSize = '200%'));
    const picture = page.getByRole('link', { name: 'Open the picture' });
    await expect.poll(async () => (await picture.boundingBox())!.width).toBe(80);
    const dates = page.getByTestId('entries').locator('time');
    const right = await dates.evaluateAll((all) => all.map((e) => e.getBoundingClientRect().right));
    expect(right.length).toBeGreaterThan(0);
    expect(Math.max(...right)).toBeLessThanOrEqual(320);
    const name = page
        .getByRole('link', { name: 'Alice Example', exact: true })
        .locator('xpath=../..');
    expect((await name.boundingBox())!.width).toBeGreaterThan(100); // the date gives way
});

test('wrong addresses are errors, and the API has the same data', async ({ page, request }) => {
    expect((await page.goto('/archive/payments'))?.status()).toBe(404);
    expect((await request.get('/archive/likes?page=0')).status()).toBe(400);
    const overview = await (await request.get('/api/v1/archive')).json();
    expect(overview.files).toEqual({ read: 1, skipped: 1, unknown: 1 });
    const likes = await (await request.get('/api/v1/archive/likes?group=post')).json();
    expect(likes).toMatchObject({ total: 30, pages: 1 });
});

test.describe('on a small phone', () => {
    test.use({ viewport: { width: 320, height: 640 } });

    test('nothing is wider than the screen', async ({ page }) => {
        for (const address of [
            '/archive',
            '/archive/profile',
            '/archive/likes',
            '/archive/gifts',
        ]) {
            await page.goto(address);
            const wide = await page.evaluate(
                () =>
                    [...document.querySelectorAll('main *')].filter(
                        (node) => node.getBoundingClientRect().right > innerWidth + 0.5,
                    ).length,
            );
            expect(wide, address).toBe(0);
        }
    });
});
