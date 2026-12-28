import { defineConfig, devices } from '@playwright/test';

/** Two paths, because the same files have to work under any. */
export const PATHS = ['/vk-backup-kit/', '/'] as const;
const PORT = 4180;
export const address = (path: (typeof PATHS)[number]) =>
    `http://localhost:${PORT + PATHS.indexOf(path)}${path}`;

const browsers = (process.env.DEMO_BROWSERS ?? 'chromium,firefox,webkit').split(',');
const all = [
    { name: 'chromium', use: devices['Desktop Chrome'] },
    { name: 'firefox', use: devices['Desktop Firefox'] },
    { name: 'webkit', use: devices['Desktop Safari'] },
];

/** Tests `dist/`, so build it before. */
export default defineConfig({
    testDir: 'tests',
    fullyParallel: true,
    forbidOnly: !!process.env.CI,
    retries: process.env.CI ? 1 : 0,
    workers: 2,
    timeout: 60_000,
    expect: { timeout: 15_000 },
    reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
    use: { trace: 'retain-on-failure', colorScheme: 'light' },
    projects: all.filter(({ name }) => browsers.includes(name)),
    webServer: PATHS.map((path, i) => ({
        command: `bun serve.ts ${PORT + i} ${path}`,
        url: address(path),
        reuseExistingServer: false,
    })),
});
