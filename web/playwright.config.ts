import { defineConfig } from '@playwright/test';

const PORT = 4174;

/** Runs against the built server and made-up data, see `tests/fixture`. */
export default defineConfig({
    testDir: 'tests/e2e',
    fullyParallel: true,
    forbidOnly: !!process.env.CI,
    retries: process.env.CI ? 1 : 0,
    workers: process.env.CI ? 2 : 4,
    reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
    use: {
        baseURL: `http://127.0.0.1:${PORT}`,
        viewport: { width: 1280, height: 800 },
        colorScheme: 'light',
        trace: 'retain-on-failure',
    },
    webServer: {
        command: 'bun run fixture test-results/.data && exec bun build/index.js',
        url: `http://127.0.0.1:${PORT}/healthz`,
        env: {
            HOST: '127.0.0.1',
            PORT: String(PORT),
            VKBACKUP_CATALOG: 'test-results/.data/catalog.sqlite',
            VKBACKUP_STORAGE_BACKEND: 'local',
            VKBACKUP_LOCAL_ROOT: 'test-results/.data/backup',
            VKBACKUP_CACHE_DIR: 'test-results/.data/cache',
            LOG_LEVEL: 'warn',
        },
        reuseExistingServer: false,
    },
});
