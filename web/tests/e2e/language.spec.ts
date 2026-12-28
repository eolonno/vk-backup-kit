import { expect, test } from '@playwright/test';
import { SETUP_URL } from '../../playwright.config.ts';

const ALICE = 2002;
const PAGES = [
    '/',
    '/people',
    `/people/${ALICE}`,
    '/archive',
    '/archive/gifts',
    '/archive/photos',
    '/stats',
    '/stats/coverage',
    `/chats/${ALICE}`,
    `/chats/${ALICE}/media`,
    `/chats/${ALICE}/stats`,
    '/search?q=a',
    '/about',
    '/backup',
];

test('the language button changes the whole site and is remembered', async ({ page }) => {
    await page.goto('/stats');
    await expect(page.locator('html')).toHaveAttribute('lang', 'en');
    await page.getByRole('button', { name: 'Русский' }).click();
    await expect(page.locator('html')).toHaveAttribute('lang', 'ru');
    await expect(page).toHaveURL('/stats');
    await expect(page.getByRole('heading', { name: 'Статистика' })).toBeVisible();
    await page.getByRole('link', { name: 'Люди' }).click(); // drawn by the browser
    await expect(page.getByRole('heading', { name: 'Люди' })).toBeVisible();
    await page.reload();
    await expect(page.getByRole('heading', { name: 'Люди' })).toBeVisible();
    await page.getByRole('button', { name: 'English' }).click();
    await expect(page.getByRole('heading', { name: 'People' })).toBeVisible();
});

test('requests at the same time get their own language', async ({ request }) => {
    const answers = await Promise.all(
        Array.from({ length: 30 }, async (_, i) => {
            const language = i % 2 ? 'ru' : 'en';
            const headers = { 'Accept-Language': language };
            return [language, await (await request.get('/stats', { headers })).text()] as const;
        }),
    );
    for (const [language, html] of answers) {
        expect(html).toContain(`<html lang="${language}"`);
        expect(html).toContain(language === 'ru' ? 'Перейти к содержимому' : 'Skip to content');
        expect(html).not.toContain(language === 'ru' ? 'Skip to content' : 'Перейти к содержимому');
    }
});

test.describe('in a Russian browser', () => {
    test.use({ locale: 'ru-RU' });

    test('every page is Russian from the start, without script errors', async ({ page }) => {
        const problems: string[] = [];
        page.on('pageerror', (error) => problems.push(error.message));
        page.on('console', (message) => {
            if (['error', 'warning'].includes(message.type())) problems.push(message.text());
        });
        for (const address of PAGES) {
            await page.goto(address);
            await expect(page.locator('html')).toHaveAttribute('lang', 'ru');
            await expect(page.getByRole('link', { name: 'Статистика' }).first()).toBeVisible();
        }
        await page.goto('/about');
        await expect(page.getByText('локальная папка')).toBeVisible();
        // No worker answers on this server.
        expect(problems.filter((text) => !/status of 502/.test(text))).toEqual([]);
    });

    test('the setup page is Russian and can be changed', async ({ page }) => {
        await page.goto(`${SETUP_URL}/setup`);
        await expect(page.getByRole('heading', { level: 1 })).toHaveText(
            'Настройка резервной копии',
        );
        await page.getByRole('button', { name: 'English' }).click();
        await expect(page.getByRole('heading', { level: 1 })).toHaveText('Set up your backup');
    });

    for (const width of [320, 375, 768, 1024, 1280]) {
        test(`longer words fit at ${width} px`, async ({ page }) => {
            await page.setViewportSize({ width, height: 800 });
            for (const address of PAGES) {
                await page.goto(address);
                const wide = await page.evaluate(() =>
                    [...document.querySelectorAll('main *, aside *')]
                        .filter(
                            (node) =>
                                !node.closest('.overflow-x-auto, .sr-only, svg') &&
                                node.getBoundingClientRect().right > innerWidth + 0.5,
                        )
                        .map((node) => node.outerHTML.slice(0, 120)),
                );
                expect(wide, address).toEqual([]);
            }
            if (width < 1024) await page.getByTestId('sidebar-toggle').click();
            const list = page.getByTestId('chat-list').filter({ visible: true });
            await expect(list).toBeVisible();
            const panel = list.locator('..');
            const over = await panel.evaluate((box) => {
                const { right } = box.getBoundingClientRect();
                return [...box.querySelectorAll('a, button')].filter(
                    (node) => node.getBoundingClientRect().right > right + 0.5,
                ).length;
            });
            expect(over).toBe(0);
        });
    }
});
