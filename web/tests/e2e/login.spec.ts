import { expect, test } from '@playwright/test';
import { LOGIN_URL } from '../../playwright.config.ts';

test('asks for a login, and stops guessing', async ({ request }) => {
    const get = (path: string, password?: string) =>
        request.get(`${LOGIN_URL}${path}`, {
            headers: password
                ? { Authorization: `Basic ${Buffer.from(`me:${password}`).toString('base64')}` }
                : {},
        });
    const first = await get('/');
    expect(first.status()).toBe(401);
    expect(first.headers()['www-authenticate']).toContain('Basic');
    for (const path of ['/', '/api/v1/chats'])
        expect((await get(path, 'right')).status()).toBe(200);

    for (let i = 0; i < 10; i++) expect((await get('/api/v1/chats', `${i}`)).status()).toBe(401);
    const blocked = await get('/api/v1/chats', 'right');
    expect(blocked.status()).toBe(429);
    expect(Number(blocked.headers()['retry-after'])).toBeGreaterThan(0);
    expect((await get('/healthz')).status()).toBe(200);
});
