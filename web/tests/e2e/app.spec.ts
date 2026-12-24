import { expect, test as base, type Page } from '@playwright/test';

const ALICE = 2002;
const TEAM = 2_000_000_001;

/** Fails on script errors and on anything that the content security policy blocks. */
const test = base.extend<{ problems: string[] }>({
    problems: [
        async ({ page }, use) => {
            const problems: string[] = [];
            page.on('pageerror', (error) => problems.push(error.message));
            page.on('console', (message) => {
                if (message.type() === 'error') problems.push(message.text());
            });
            await use(problems);
            // The sample video is not a real one, and some tests open missing pages.
            expect(problems.filter((text) => !/status of (404|400)/.test(text))).toEqual([]);
        },
        { auto: true },
    ],
});

const conversation = (page: Page) => page.getByTestId('conversation');
const settled = (page: Page) => expect(conversation(page)).toHaveAttribute('aria-busy', 'false');

test('the chat list can be filtered, and opens a chat', async ({ page }) => {
    await page.goto('/');
    const list = page.getByTestId('chat-list');
    await expect(list.getByRole('link')).toHaveCount(5);
    await page.getByRole('button', { name: 'Groups' }).click();
    await expect(list.getByRole('link')).toHaveCount(1);
    await page.getByRole('button', { name: 'All', exact: true }).click();
    await page.getByRole('searchbox', { name: 'Find a chat' }).fill('горы');
    await list.getByRole('link').click();
    await expect(page).toHaveURL(`/chats/${TEAM}`);
    await expect(page.getByRole('heading', { name: 'Поход в горы' })).toBeVisible();
    await expect(conversation(page).getByText('Я возьму палатку')).toBeVisible();
    await expect(conversation(page).getByText('Борис Примеров left the chat')).toBeVisible();
});

test('a chat opens at its end and loads older messages without jumping', async ({ page }) => {
    await page.goto(`/chats/${ALICE}`);
    await settled(page);
    await expect(conversation(page).getByText('Спасибо!')).toBeInViewport();
    // Only a part of the 410 messages is in the document.
    expect(await page.locator('article').count()).toBeLessThan(70);

    await conversation(page).hover();
    await expect(async () => {
        await page.mouse.wheel(0, -4000);
        await expect(conversation(page).getByText('Beginning of the chat')).toBeInViewport({
            timeout: 100,
        });
    }).toPass({ timeout: 20_000 });
    await expect(conversation(page).getByText('Tomorrow? (0)', { exact: true })).toBeInViewport();
    await expect(page.getByTestId('current-day')).toHaveText('1 January 2020');
});

test('a link to a message and a jump to a date open the right place', async ({ page }) => {
    await page.goto(`/chats/${ALICE}?date=2020-02-10`);
    await settled(page);
    await expect(conversation(page).getByText('Tomorrow? (160)', { exact: true })).toBeInViewport();

    await page.goto(`/chats/${ALICE}?m=300`);
    await settled(page);
    await expect(page.locator('[data-message="300"]')).toBeInViewport();
    await page.getByRole('button', { name: 'Latest messages' }).click();
    await expect(page).toHaveURL(`/chats/${ALICE}`);
    await expect(conversation(page).getByText('Спасибо!')).toBeInViewport();
});

test('message texts are never treated as HTML', async ({ page }) => {
    await page.goto(`/chats/${ALICE}?date=2021-03-05`);
    await settled(page);
    await expect(conversation(page).getByText('<img src=x onerror=alert(1)>')).toBeAttached();
    await expect(conversation(page).locator('img[src="x"]')).toHaveCount(0);
    const link = conversation(page).getByRole('link', { name: 'https://example.com/a?b=1&c=2' });
    await expect(link).toHaveAttribute('rel', /noopener/);
});

test('an album opens in the viewer, which has an address of its own', async ({ page }) => {
    await page.goto(`/chats/${ALICE}`);
    await settled(page);
    const photo = page.getByTestId('album-item').first();
    await photo.scrollIntoViewIfNeeded();
    await photo.click();
    const viewer = page.getByTestId('viewer');
    await expect(viewer.getByRole('img')).toBeVisible();
    await expect(page).toHaveURL(/view=\d+/);
    const first = page.url();
    await page.keyboard.press('ArrowRight');
    await expect(page).not.toHaveURL(first);
    await page.keyboard.press('ArrowLeft');
    await expect(page).toHaveURL(first);
    await viewer.getByRole('button', { name: 'Zoom in' }).click();
    await expect(viewer.getByRole('button', { name: 'Zoom out' })).toBeEnabled();
    await page.keyboard.press('Escape');
    await expect(viewer).toBeHidden();
    await expect(page).toHaveURL(`/chats/${ALICE}`);

    await page.goto(first);
    await expect(page.getByTestId('viewer').getByRole('img')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page).toHaveURL(`/chats/${ALICE}`);
});

test('the viewer shows the picture that was opened last', async ({ page, request }) => {
    const list = await request.get(`/api/v1/chats/${ALICE}/media?kind=photo`);
    const { items } = (await list.json()) as { items: { id: number }[] };
    const [a, b] = [items[0]!, items.at(-1)!];
    let first = true;
    let letGo = () => {};
    const release = new Promise<void>((resolve) => (letGo = resolve));
    // The list around the first picture is late, and has nothing but that picture.
    await page.route(/\/media\?.*around=/, async (route) => {
        const response = await route.fetch();
        const body = await response.json();
        const wanted = Number(new URL(route.request().url()).searchParams.get('around'));
        body.items = body.items.filter((item: { id: number }) => item.id === wanted);
        body.newer = body.older = false;
        if (first) {
            first = false;
            await release;
        }
        await route.fulfill({ response, json: body });
    });
    const asked = page.waitForRequest(/\/media\?.*around=/);
    await page.goto(`/chats/${ALICE}/media?view=${a.id}`);
    await asked;
    await expect(page.getByTestId('viewer')).toBeVisible();
    await page.keyboard.press('Escape');
    await page.locator(`a[href$="view=${b.id}"]`).click();
    await expect(page).toHaveURL(new RegExp(`view=${b.id}$`));
    await expect(page.getByTestId('viewer')).toBeVisible();
    letGo();
    await expect(page.getByTestId('viewer').getByRole('img')).toBeVisible();
});

test('a voice message shows its length and plays', async ({ page }) => {
    await page.goto(`/chats/${ALICE}`);
    await settled(page);
    const voice = page.getByTestId('voice');
    await voice.scrollIntoViewIfNeeded();
    await expect(voice.getByText('0:03')).toBeVisible();
    await voice.getByRole('button', { name: /^Play:/ }).click();
    await expect(voice.getByRole('button', { name: /^Pause:/ })).toBeVisible();
});

test('missing files say why', async ({ page }) => {
    await page.goto(`/chats/${ALICE}`);
    await settled(page);
    const chip = page.getByTestId('missing').filter({ hasText: 'in a private album' });
    await chip.scrollIntoViewIfNeeded();
    await chip.click();
    await expect(page.getByRole('link', { name: 'Open on VK' })).toHaveAttribute(
        'href',
        'https://vk.com/photo2002_1',
    );
});

test('the gallery shows media by month, and files as a list', async ({ page }) => {
    await page.goto(`/chats/${ALICE}/media`);
    await expect(page.getByTestId('gallery-item')).toHaveCount(5);
    await expect(page.getByRole('heading', { name: 'March 2021' })).toBeVisible();
    await page.getByRole('link', { name: 'Files' }).click();
    await expect(page.getByTestId('document')).toHaveCount(2);
});

test('search finds Cyrillic, marks it, and leads to the message', async ({ page }) => {
    await page.goto('/');
    const field = page.getByRole('searchbox', { name: 'Search all messages' });
    await expect(async () => {
        await page.keyboard.press('/');
        await expect(field).toBeFocused({ timeout: 300 });
    }).toPass();
    await field.fill('');
    await page.keyboard.type('елка');
    await page.keyboard.press('Enter');
    const hit = page.getByTestId('search-hit');
    await expect(hit).toHaveCount(1);
    await expect(hit.locator('mark')).toHaveText('ёлка');
    await hit.click();
    await expect(page).toHaveURL(new RegExp(`/chats/${ALICE}\\?m=\\d+`));
    await expect(conversation(page).getByText('Зелёная ёлка на площади')).toBeInViewport();
});

test('search filters are part of the address, and more results load', async ({ page }) => {
    await page.goto('/search?q=noon');
    await expect(page.getByRole('status')).toHaveText('100 messages');
    await expect(async () => {
        await page.getByTestId('search-hit').last().scrollIntoViewIfNeeded();
        await expect(page.getByTestId('search-hit')).toHaveCount(100, { timeout: 200 });
    }).toPass();
    await page.getByRole('button', { name: 'From: Anyone' }).click();
    await page.getByRole('option', { name: 'Me' }).click();
    await expect(page).toHaveURL('/search?q=noon&sender=me');
    await expect(page.getByText('Nothing found')).toBeVisible();
    await page.getByRole('button', { name: 'Clear filters' }).click();
    await expect(page.getByRole('status')).toHaveText('100 messages');
});

test('statistics draw charts from the data', async ({ page }) => {
    await page.goto('/stats');
    await expect(page.getByTestId('figures')).toContainText('417');
    await expect(page.getByTestId('month-chart').locator('path, rect').first()).toBeAttached();
    await expect(page.getByTestId('calendar')).toBeVisible();
    await expect(page.getByRole('combobox', { name: 'Year' })).toHaveValue('2020');
    await page.getByRole('link', { name: 'Backup coverage' }).click();
    await expect(page).toHaveURL('/stats/coverage');
    await expect(page.getByText('In a private album')).toBeVisible();
    await page.goto(`/chats/${TEAM}/stats`);
    await expect(page.getByTestId('participants').getByRole('listitem')).toHaveCount(3);
});

test('the theme follows the system until one is chosen', async ({ page }) => {
    const dark = () => page.evaluate(() => document.documentElement.classList.contains('dark'));
    await page.emulateMedia({ colorScheme: 'dark' });
    await page.goto('/');
    expect(await dark()).toBe(true);
    await page.getByRole('button', { name: 'Light theme' }).click();
    expect(await dark()).toBe(false);
    await page.reload();
    expect(await dark()).toBe(false);
    await expect(page.getByRole('button', { name: 'Light theme' })).toHaveAttribute(
        'aria-pressed',
        'true',
    );
});

test('the command palette jumps to a chat', async ({ page }) => {
    await page.goto('/about');
    await expect(page.getByRole('heading', { name: 'About this backup' })).toBeVisible();
    await expect(async () => {
        await page.keyboard.press('Control+k');
        await expect(page.getByPlaceholder('Chat or page')).toBeFocused({ timeout: 500 });
    }).toPass();
    await page.keyboard.type('alice');
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(`/chats/${ALICE}`);
});

test.describe('on a phone', () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

    test('the chat list is a drawer, and nothing is wider than the screen', async ({ page }) => {
        for (const path of [
            '/',
            `/chats/${ALICE}`,
            `/chats/${ALICE}/media`,
            '/stats',
            '/search?q=noon',
        ]) {
            await page.goto(path);
            const wide = await page.evaluate(
                () => document.documentElement.scrollWidth - window.innerWidth,
            );
            expect(wide, path).toBeLessThanOrEqual(0);
        }
        await page.goto('/');
        await expect(async () => {
            await page.getByTestId('sidebar-toggle').click();
            await expect(page.getByRole('dialog')).toBeVisible({ timeout: 500 });
        }).toPass();
        await page.getByRole('dialog').getByRole('link', { name: /Поход/ }).click();
        await expect(page.getByRole('dialog')).toBeHidden();
        await expect(page).toHaveURL(`/chats/${TEAM}`);
    });
});

test('a missing page explains itself', async ({ page }) => {
    await page.goto('/chats/42');
    await expect(page.getByRole('heading', { name: 'This page does not exist' })).toBeVisible();
});
