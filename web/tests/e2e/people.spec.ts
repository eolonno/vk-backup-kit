import { expect, test } from '@playwright/test';

const ALICE = 2002;
const BORIS = 3003;
const CLARA = 4004;
const SHOP = -5005;

test('people can be found, filtered and opened', async ({ page }) => {
    await page.goto('/');
    await page
        .getByRole('navigation', { name: 'Main' })
        .getByRole('link', { name: 'People' })
        .click();
    await expect(page).toHaveURL('/people');
    const list = page.getByTestId('people');
    await expect(list.getByRole('link')).toHaveCount(4);
    await expect(list.getByRole('link').first()).toContainText('Alice Example');

    await page.getByRole('link', { name: 'Communities' }).click();
    await expect(page).toHaveURL('/people?kind=communities');
    await expect(list.getByRole('link')).toHaveCount(1);
    await page.getByRole('link', { name: 'All', exact: true }).click();

    await page.getByRole('searchbox', { name: 'Find a person' }).fill('приме');
    await expect(page).toHaveURL(/q=/);
    await expect(list.getByRole('link')).toHaveCount(1);
    await list.getByRole('link').click();
    await expect(page).toHaveURL(`/people/${BORIS}`);
    await expect(page.getByRole('heading', { name: 'Борис Примеров' })).toBeVisible();
    await expect(page.getByText('No longer a friend')).toBeVisible();
    await expect(page.getByText('The text is not in the catalog')).toBeVisible();
    expect(await page.getByText('Gift without a message').count()).toBe(0);
});

test('a search for nobody says so', async ({ page }) => {
    await page.goto('/people?q=nobody');
    await expect(page.getByText('Nobody matches')).toBeVisible();
});

test('a person has messages, chats, gifts and earlier names', async ({ page }) => {
    await page.goto(`/people/${ALICE}`);
    await expect(page.getByTestId('figures')).toContainText('Messages from them 207');
    await expect(page.getByText('Alice Before')).toBeVisible();
    await expect(page.getByText('Friends since 9 Aug 2017')).toBeVisible();
    // Texts of others are never treated as HTML.
    await expect(page.getByText('Happy <b>birthday</b>')).toBeVisible();
    await expect(page.getByRole('link', { name: 'Open on VK' })).toHaveAttribute(
        'href',
        `https://vk.com/id${ALICE}`,
    );
    await page.getByRole('link', { name: 'Search their messages' }).click();
    await expect(page).toHaveURL(`/search?sender=${ALICE}`);
    await page.goBack();
    await page
        .getByTestId('person-chats')
        .getByRole('link', { name: /Поход в горы/ })
        .click();
    await expect(page).toHaveURL('/chats/2000000001');
});

test('someone who never wrote has a page as well', async ({ page }) => {
    await page.goto(`/people/${CLARA}`);
    await expect(page.getByText('Friend request')).toBeVisible();
    await expect(page.getByText('No messages in this archive.')).toBeVisible();
    expect(await page.getByRole('link', { name: 'Search their messages' }).count()).toBe(0);
    await page.goto(`/people/${SHOP}`);
    await expect(page.getByRole('heading', { name: 'Sample Shop' })).toBeVisible();
});

test('names in a group chat and its statistics lead to the person', async ({ page }) => {
    await page.goto('/chats/2000000001');
    await page
        .getByTestId('conversation')
        .getByRole('link', { name: 'Борис Примеров', exact: true })
        .first()
        .click();
    await expect(page).toHaveURL(`/people/${BORIS}`);
    await page.goto('/chats/2000000001/stats');
    await page
        .getByTestId('participants')
        .getByRole('link', { name: 'Alice Example', exact: true })
        .click();
    await expect(page).toHaveURL(`/people/${ALICE}`);
    await page.goto(`/chats/${ALICE}`);
    await page.getByRole('heading', { name: 'Alice Example' }).getByRole('link').click();
    await expect(page).toHaveURL(`/people/${ALICE}`);
});

test('unknown people and wrong filters are errors', async ({ page, request }) => {
    expect((await page.goto('/people/123456'))?.status()).toBe(404);
    expect((await page.goto('/people/2000000001'))?.status()).toBe(404);
    for (const query of ['kind=x', 'page=0', 'page=x'])
        expect((await request.get(`/people?${query}`)).status()).toBe(400);
});

test('the API has the same data', async ({ request }) => {
    const list = await (await request.get('/api/v1/people/list?kind=friends')).json();
    expect(list).toMatchObject({ total: 1, page: 1, pages: 1, people: [{ id: ALICE }] });
    const person = await (await request.get(`/api/v1/people/${ALICE}`)).json();
    expect(person).toMatchObject({ messages: 207, friend: { current: true } });
    expect((await request.get('/api/v1/people/123456')).status()).toBe(404);
});

test.describe('on a small phone', () => {
    test.use({ viewport: { width: 320, height: 640 } });

    test('nothing is wider than the screen', async ({ page }) => {
        for (const address of ['/people', `/people/${ALICE}`]) {
            await page.goto(address);
            const wide = await page.evaluate(
                () =>
                    [...document.querySelectorAll('main *')].filter(
                        (node) => node.getBoundingClientRect().right > innerWidth + 0.5,
                    ).length,
            );
            expect(wide, address).toBe(0);
        }
        await page.getByTestId('sidebar-toggle').click();
        const links = page.getByRole('navigation', { name: 'Main' }).getByRole('link');
        await expect(links).toHaveCount(6);
        for (const link of await links.all()) {
            const { x, width } = (await link.boundingBox())!;
            expect(x + width).toBeLessThanOrEqual(272);
        }
    });
});
