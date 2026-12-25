import { expect, test } from '@playwright/test';
import { LOGIN_URL } from '../../playwright.config.ts';

const basic = (password: string) => `Basic ${Buffer.from(`me:${password}`).toString('base64')}`;

test('asks for a login, and stops guessing', async ({ request }, { retry, repeatEachIndex }) => {
    const address = `10.0.${retry}.${repeatEachIndex + 1}`;
    const get = (path: string, password?: string) =>
        request.get(`${LOGIN_URL}${path}`, {
            headers: {
                'X-Real-IP': address,
                ...(password ? { Authorization: basic(password) } : {}),
            },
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
    const other = await request.get(`${LOGIN_URL}/api/v1/chats`, {
        headers: {
            'X-Real-IP': `10.1.${retry}.${repeatEachIndex + 1}`,
            Authorization: basic('right'),
        },
    });
    expect(other.status()).toBe(200);
});

test('works if the address of a visitor is not known', async ({ request }) => {
    const get = (headers = {}) => request.get(`${LOGIN_URL}/api/v1/chats`, { headers });
    expect((await get()).status()).toBe(401);
    expect((await get({ Authorization: basic('right') })).status()).toBe(200);
});

test('only a page that asks for it gets a 401 without the login window', async ({ request }) => {
    const get = (headers = {}) => request.get(`${LOGIN_URL}/api/v1/backup`, { headers });
    const usual = await get();
    expect(usual.status()).toBe(401);
    expect(usual.headers()['www-authenticate']).toContain('Basic');
    const quiet = await get({ 'X-No-Login-Window': '1' });
    expect(quiet.status()).toBe(401);
    expect(quiet.headers()['www-authenticate']).toBeUndefined();
});
