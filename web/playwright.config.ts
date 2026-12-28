import { defineConfig } from '@playwright/test';

const PORT = 4174;
const SETUP_PORT = 4175;
export const SETUP_URL = `http://127.0.0.1:${SETUP_PORT}`;
export const SETUP_DATA = 'test-results/.setup';
const BACKUP_PORT = 4177;
export const BACKUP_URL = `http://127.0.0.1:${BACKUP_PORT}`;
const PROXY_PORT = 4178;
/** The three servers once more, under paths that they do not know. */
export const PREFIX_URL = `http://127.0.0.1:${PROXY_PORT}/my/backup`;
export const PREFIX_SETUP_URL = `http://127.0.0.1:${PROXY_PORT}/new`;
export const PREFIX_BACKUP_URL = `http://127.0.0.1:${PROXY_PORT}/work`;
export const BACKUP_SOCKET = 'test-results/worker.sock';

const server = (port: number, data: string, catalog: string, env = {}) => ({
    command: `bun run fixture ${data} && exec bun build/index.js`,
    url: `http://127.0.0.1:${port}/healthz`,
    env: {
        HOST: '127.0.0.1',
        PORT: String(port),
        VKBACKUP_CATALOG: `${data}/${catalog}`,
        VKBACKUP_STATUS_FILE: `${data}/status.json`,
        VKBACKUP_WORKER_SOCKET: `${data}/none.sock`,
        VKBACKUP_STORAGE_BACKEND: 'local',
        VKBACKUP_LOCAL_ROOT: `${data}/backup`,
        VKBACKUP_CACHE_DIR: `${data}/cache`,
        LOG_LEVEL: 'warn',
        BODY_SIZE_LIMIT: 'Infinity', // as in the Dockerfile
        ...env,
    },
    reuseExistingServer: false,
});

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
    webServer: [
        server(PORT, 'test-results/.data', 'catalog.sqlite'),
        // The catalog appears only during the test.
        server(SETUP_PORT, SETUP_DATA, 'published.sqlite'),
        // `backup-page.spec.ts` answers on the socket.
        server(BACKUP_PORT, 'test-results/.backup', 'catalog.sqlite', {
            VKBACKUP_WORKER_SOCKET: BACKUP_SOCKET,
        }),
        {
            command: `exec bun tests/fixture/proxy.ts ${PROXY_PORT} /my/backup=${PORT} /new=${SETUP_PORT} /work=${BACKUP_PORT}`,
            url: `http://127.0.0.1:${PROXY_PORT}/healthz`,
            reuseExistingServer: false,
        },
    ],
});
