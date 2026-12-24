import { afterAll, describe, expect, test } from 'bun:test';
import {
    chmodSync,
    existsSync,
    mkdtempSync,
    readdirSync,
    rmSync,
    symlinkSync,
    writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { parseConfig } from './config/index.ts';
import { clientKey, LoginGuard, loginMatches } from './http/auth.ts';
import { hostAllowed } from './http/host.ts';
import { contentType, etagMatches, parseRange } from './http/file.ts';
import { mediaKinds, messagePosition, searchFilter } from './http/params.ts';
import { redact } from './log/index.ts';
import { pageLink, reasonFor } from './db/meaning.ts';
import { Limit } from './storage/limit.ts';
import { LocalStorage } from './storage/local.ts';
import { RcloneStorage } from './storage/rclone.ts';
import { ThumbCache } from './thumbs/cache.ts';
import { Clock, dayToIso, isIsoDate, normalizeTimezone } from './time.ts';

const root = mkdtempSync(join(tmpdir(), 'vkweb-unit-'));
afterAll(() => rmSync(root, { recursive: true, force: true }));

describe('config', () => {
    const local = { VKBACKUP_LOCAL_ROOT: '/backup' };

    test('has defaults, and treats empty variables as unset', () => {
        const config = parseConfig({ ...local, VKBACKUP_VIEWER_USER: '', LOG_LEVEL: '' });
        expect(config).toMatchObject({
            storage: { backend: 'local', root: '/backup' },
            timezone: '+03:00',
            preferEnriched: true,
            login: null,
            logLevel: 'info',
        });
    });

    test('names every wrong variable, but not its value', () => {
        const read = () =>
            parseConfig({
                VKBACKUP_STORAGE_BACKEND: 'rclone',
                VKBACKUP_VIEWER_PASSWORD: 'hunter2',
                VKBACKUP_TIMEZONE: 'Mars/Base',
            });
        expect(read).toThrow('VKBACKUP_TIMEZONE');
        expect(read).not.toThrow('hunter2');
        expect(() => parseConfig({ ...local, VKBACKUP_VIEWER_PASSWORD: 'hunter2' })).toThrow(
            'both the user and the password',
        );
        expect(() =>
            parseConfig({ VKBACKUP_STORAGE_BACKEND: 'rclone', VKBACKUP_RCLONE_REMOTE: '--x:' }),
        ).toThrow('VKBACKUP_RCLONE_REMOTE');
    });
});

describe('time', () => {
    test('reads the time zones that the Python side accepts', () => {
        expect(
            ['UTC+03:00', '+3', 'utc', 'gmt-0530', 'Europe/Berlin'].map(normalizeTimezone),
        ).toEqual(['+03:00', '+03:00', 'UTC', '-05:30', 'Europe/Berlin']);
        expect(normalizeTimezone('UTC+25')).toBeNull();
    });

    test('follows daylight saving time', () => {
        const clock = new Clock('Europe/Berlin');
        const at = (iso: string) => Date.parse(iso) / 1000;
        expect(clock.time(at('2024-03-31T00:59:00Z'))).toBe('01:59');
        expect(clock.time(at('2024-03-31T01:00:00Z'))).toBe('03:00');
        expect(clock.time(at('2024-07-01T12:00:00Z'))).toBe('14:00');
        for (const day of ['2024-03-31', '2024-04-01', '2024-10-27', '2024-10-28']) {
            expect(clock.date(clock.startOf(day))).toBe(day);
            expect(clock.time(clock.startOf(day))).toBe('00:00');
        }
    });

    test('splits a moment into day, hour and weekday', () => {
        const parts = new Clock('+03:00').parts(Date.parse('2026-12-24T22:30:00Z') / 1000);
        expect(dayToIso(parts.day)).toBe('2026-12-25');
        expect(parts).toMatchObject({ hour: 1, weekday: 4 });
    });

    test('checks dates', () => {
        expect(isIsoDate('2024-02-29')).toBe(true);
        for (const bad of ['2023-02-29', '2024-1-1', 'today', '2024-13-01'])
            expect(isIsoDate(bad)).toBe(false);
    });
});

describe('http', () => {
    test('ranges', () => {
        expect(parseRange('bytes=0-99', 1000)).toEqual({ start: 0, length: 100 });
        expect(parseRange('bytes=900-', 1000)).toEqual({ start: 900, length: 100 });
        expect(parseRange('bytes=-50', 1000)).toEqual({ start: 950, length: 50 });
        expect(parseRange('bytes=990-5000', 1000)).toEqual({ start: 990, length: 10 });
        expect(parseRange('bytes=1000-', 1000)).toBe('invalid');
        expect(parseRange('bytes=-0', 1000)).toBe('invalid');
        for (const ignored of [null, 'bytes=-', 'bytes=5-1', 'bytes=0-1,5-6', 'items=0-1'])
            expect(parseRange(ignored, 1000)).toBeNull();
    });

    test('only media is shown by the browser', () => {
        expect(contentType('image/jpeg', 'jpg')).toEqual({ type: 'image/jpeg', inline: true });
        expect(contentType('application/octet-stream', 'mp4')).toEqual({
            type: 'video/mp4',
            inline: true,
        });
        expect(contentType('application/pdf', 'pdf').inline).toBe(false);
        for (const type of ['text/html', 'image/svg+xml', 'x\r\nSet-Cookie: a=b'])
            expect(contentType(type, 'bin')).toEqual({
                type: 'application/octet-stream',
                inline: false,
            });
    });

    test('etags', () => {
        expect(etagMatches('"a", W/"b"', '"b"')).toBe(true);
        expect(etagMatches(null, '"b"')).toBe(false);
    });

    test('login', () => {
        const login = { user: 'me', password: 'пароль:1' };
        const header = (text: string) => `Basic ${Buffer.from(text).toString('base64')}`;
        expect(loginMatches(header('me:пароль:1'), login)).toBe(true);
        for (const bad of [null, '', 'Basic', header('me:'), header('me:пароль:1').slice(6)])
            expect(loginMatches(bad, login)).toBe(false);
    });

    describe('failed logins', () => {
        const login = { user: 'me', password: 'right' };
        const basic = (password: string) =>
            `Basic ${Buffer.from(`me:${password}`).toString('base64')}`;
        const setup = () => {
            const clock = { now: 0 };
            const guard = new LoginGuard({
                limit: 3,
                blockMs: 60_000,
                clients: 2,
                now: () => clock.now,
            });
            const attempt = (client: string, password: string | null) =>
                guard.check(client, password === null ? null : basic(password), login);
            return { clock, attempt };
        };

        test('block an address for a while, also for the right password', () => {
            const { clock, attempt } = setup();
            for (const guess of ['1', '2', '3']) expect(attempt('a', guess)).toBe('wrong');
            expect(attempt('a', 'right')).toEqual({ retryAfter: 60 });
            expect(attempt('b', 'right')).toBe('ok');
            clock.now = 59_500;
            expect(attempt('a', '4')).toEqual({ retryAfter: 1 });
            clock.now = 60_000;
            expect(attempt('a', 'right')).toBe('ok');
        });

        test('do not count without a password, or for the same one again', () => {
            const { attempt } = setup();
            for (let i = 0; i < 9; i++) {
                expect(attempt('a', null)).toBe('wrong');
                expect(attempt('a', 'old')).toBe('wrong');
            }
            expect(attempt('a', 'right')).toBe('ok');
        });

        test('are not forgotten after a success, only after some time', () => {
            const { clock, attempt } = setup();
            attempt('a', '1');
            attempt('a', '2');
            expect(attempt('a', 'right')).toBe('ok');
            attempt('a', '3');
            expect(attempt('a', 'right')).toEqual({ retryAfter: 60 });
            clock.now = 200_000;
            attempt('a', '4');
            attempt('a', '5');
            expect(attempt('a', 'right')).toBe('ok');
        });

        test('count again from the last one', () => {
            const { clock, attempt } = setup();
            attempt('a', '1');
            clock.now = 40_000;
            attempt('a', '2');
            clock.now = 70_000; // a minute after the first, but not after the last
            attempt('a', '3');
            expect(attempt('a', 'right')).toEqual({ retryAfter: 60 });
        });

        test('that are repeated do not keep the older ones alive', () => {
            const { clock, attempt } = setup();
            attempt('a', '1');
            attempt('a', '2');
            clock.now = 50_000;
            attempt('a', '2');
            clock.now = 60_000;
            attempt('a', '3');
            expect(attempt('a', 'right')).toBe('ok');
        });

        test('drop the address that failed longest ago', () => {
            const { attempt } = setup();
            attempt('a', '1');
            attempt('b', '1');
            attempt('a', '2');
            attempt('c', '1');
            attempt('a', '3');
            expect(attempt('a', 'right')).toEqual({ retryAfter: 60 });
        });

        test('know an IPv6 address in every spelling', () => {
            expect(() => clientKey('fd00:1:2:3::1.2.3.4')).not.toThrow();
            expect(clientKey('FD00:0001:0:0::5')).toBe(clientKey('fd00:1::6'));
            expect(clientKey('::ffff:10.0.0.1%eth0')).toBe(clientKey('10.0.0.1'));
        });

        test('are counted together for the addresses of one IPv6 network', () => {
            expect(clientKey('::ffff:10.0.0.1')).toBe(clientKey('10.0.0.1'));
            expect(clientKey('fd00:1:2:3::5')).toBe(clientKey('fd00:1:2:3:aaaa::6'));
            expect(clientKey('fe80::1%eth0')).toBe(clientKey('fe80::2'));
            expect(clientKey('fd00::1:2:3:4:5')).toBe(clientKey('fd00:0:0:1::9'));
            expect(clientKey('fd00::1:2:3:4:5')).not.toBe(clientKey('fd00::2:2:3:4:5'));
            expect(clientKey('fd00:1:2:3::5')).not.toBe(clientKey('fd00:1:2:4::5'));
            expect(clientKey('10.0.0.1')).not.toBe(clientKey('10.0.0.2'));
        });

        test('are kept for so many addresses only', () => {
            const { attempt } = setup();
            for (const guess of ['1', '2', '3']) attempt('a', guess);
            attempt('b', '1');
            attempt('c', '1');
            expect(attempt('a', 'right')).toBe('ok');
        });
    });

    test('foreign host names', () => {
        const names = parseConfig({
            VKBACKUP_LOCAL_ROOT: '/backup',
            VKBACKUP_VIEWER_ALLOWED_HOSTS: 'VK.example.org, nas.local',
        }).allowedHosts;
        for (const host of ['127.0.0.1:80', '[::1]:80', 'nas:80', 'nas.local', 'vk.example.org.'])
            expect(hostAllowed(host, names), host).toBe(true);
        for (const host of ['evil.example', '127.0.0.1.evil.example:80'])
            expect(hostAllowed(host, names), host).toBe(false);
    });

    test('parameters', () => {
        const query = (text: string) => new URLSearchParams(text);
        expect(messagePosition(query('date=2024-01-31'))).toEqual({
            at: 'date',
            date: '2024-01-31',
        });
        expect(() => messagePosition(query('before=1&after=2'))).toThrow('only one');
        expect(() => messagePosition(query('date=soon'))).toThrow('date');
        expect(mediaKinds(query('kind=audio,other'), ['photo'])).toEqual(['audio', 'other']);
        expect(() => mediaKinds(query("kind=x'"), ['photo'])).toThrow('kind');
        expect(searchFilter(query('q=a&sender=me&chat=-5'))).toMatchObject({
            sender: 'me',
            chat: -5,
        });
        expect(() => searchFilter(query('chat=1e3'))).toThrow('chat');
    });

    test('log lines carry no credentials or signed links', () => {
        const text = redact('GET https://user:pw@host/x?sig=abc failed, password=abc');
        expect(text).not.toMatch(/pw|abc/);
        expect(text).toContain('host/x');
        const options = redact('bad remote x,secret_access_key=abc,access_key_id=abc:y');
        expect(options).not.toContain('abc');
    });
});

describe('meaning', () => {
    test('reasons', () => {
        expect(reasonFor('not_found_or_denied', 'gone: doc deleted', null)).toBe('deleted');
        expect(reasonFor('not_found_or_denied', '', 404)).toBe('deleted');
        expect(reasonFor('not_found_or_denied', '', 403)).toBe('gone_or_denied');
        expect(reasonFor('excluded', 'removed by hand', null)).toBe('removed_from_backup');
        expect(reasonFor(null, '', null)).toBe('pending');
    });

    test('links', () => {
        expect(pageLink('javascript:alert(1)', 'external', '')).toBeNull();
        expect(pageLink('https://example.com/f?sig=1', 'direct', '')).toBeNull();
        expect(pageLink('https://example.com/', 'external', '')).toBe('https://example.com/');
    });
});

const read = async (stream: Promise<ReadableStream<Uint8Array>>) =>
    new Response(await stream).text();

describe('local storage', () => {
    writeFileSync(join(root, 'a.txt'), '0123456789');
    const storage = new LocalStorage(root);

    test('reads parts of files', async () => {
        expect(await storage.stat('a.txt')).toBe(10);
        expect(await storage.stat('b.txt')).toBeNull();
        expect(await read(storage.read('a.txt', { start: 3, length: 4 }))).toBe('3456');
    });

    test('stays in its folder', async () => {
        symlinkSync('/etc', join(root, 'link'));
        for (const path of ['../x', '/etc/passwd', 'a/../../x', 'a\\b', 'link/passwd'])
            await expect(storage.stat(path)).rejects.toThrow();
    });
});

describe('rclone storage', () => {
    // Stands in for rclone: `cat` and `lsjson` on the folder of this test.
    const binary = join(root, 'rclone');
    writeFileSync(
        binary,
        `#!/bin/sh
for last; do :; done
file="${root}/\${last#remote:}"
case "$1 $last" in
    *slow*) exec sleep 30 ;;
    *endless*) exec cat /dev/zero ;;
    *short*) printf 012; exit 0 ;;
    *broken*) printf 012; echo "failed https://u:secret@host/?t=1" >&2; exit 1 ;;
esac
[ -f "$file" ] || { echo "not found" >&2; exit 4; }
if [ "$1" = lsjson ]; then echo "{\\"Size\\":$(wc -c < "$file"),\\"IsDir\\":false}"
else tail -c "+$(($3 + 1))" "$file" | head -c "$5"; fi
`,
    );
    chmodSync(binary, 0o755);
    const storage = new RcloneStorage({
        remote: 'remote:',
        binary,
        timeoutMs: 400,
        concurrency: 1,
    });

    test('reads parts of files', async () => {
        expect(await storage.stat('a.txt')).toBe(10);
        expect(await storage.stat('nope.txt')).toBeNull();
        expect(await read(storage.read('a.txt', { start: 3, length: 4 }))).toBe('3456');
    });

    test('reports failures before and during a transfer', async () => {
        await expect(storage.read('nope.txt', { start: 0, length: 1 })).rejects.toThrow('exit 4');
        await expect(read(storage.read('short', { start: 0, length: 9 }))).rejects.toThrow('short');
        const failure = read(storage.read('broken', { start: 0, length: 9 }));
        await expect(failure).rejects.toThrow('exit 1');
        await expect(failure).rejects.not.toThrow('secret');
    });

    test('ends processes that hang or that nobody waits for', async () => {
        await expect(storage.stat('slow')).rejects.toThrow('in time');
        const abort = new AbortController();
        const pending = storage.read('slow', { start: 0, length: 1 }, abort.signal);
        setTimeout(() => abort.abort(), 50);
        await expect(pending).rejects.toThrow('abort');
        // With one place only, this shows that the others have left.
        expect(await storage.stat('a.txt')).toBe(10);
        const stream = await storage.read('a.txt', { start: 0, length: 10 });
        await stream.cancel();
        expect(await storage.stat('a.txt')).toBe(10);
    });

    test.skipIf(!existsSync('/proc/self/fd'))(
        'leaves nothing open when clients leave early',
        async () => {
            const open = () => readdirSync('/proc/self/fd').length;
            const range = { start: 0, length: 1e9 };
            const before = open();
            for (let i = 0; i < 20; i++) {
                const unread = await storage.read('endless', range);
                await unread.cancel();
                const reader = (await storage.read('endless', range)).getReader();
                await reader.read();
                await reader.cancel();
                const abort = new AbortController();
                const aborted = (await storage.read('endless', range, abort.signal)).getReader();
                await aborted.read();
                abort.abort();
                await expect(
                    (async () => {
                        while (!(await aborted.read()).done);
                    })(),
                ).rejects.toThrow('abort');
            }
            for (let i = 0; i < 40 && open() > before + 5; i++) await Bun.sleep(50);
            expect(open()).toBeLessThanOrEqual(before + 5);
        },
        20_000,
    );

    test('does not show credentials of a remote', () => {
        const remote = ':webdav,url=https://x,pass=secret:dir';
        expect(new RcloneStorage({ remote }).label).toBe('rclone');
        const named = new RcloneStorage({ remote: 'store,pass=secret:dir' });
        expect(named.label).toBe('rclone (store)');
    });

    test('streams that nobody reads do not block short work, and others wait only so long', async () => {
        const busy = new RcloneStorage({ remote: 'remote:', binary, concurrency: 1, queueMs: 100 });
        const abort = new AbortController();
        const hanging = busy.read('slow', { start: 0, length: 1 }, abort.signal);
        hanging.catch(() => {});
        expect(await busy.stat('a.txt')).toBe(10);
        const short = busy.read('a.txt', { start: 0, length: 2 }, undefined, 'short');
        expect(await read(short)).toBe('01');
        await expect(busy.read('a.txt', { start: 0, length: 2 })).rejects.toThrow('too many');
        abort.abort();
        await expect(hanging).rejects.toThrow();
        expect(await read(busy.read('a.txt', { start: 0, length: 2 }))).toBe('01');
    });
});

test('limit lets only so many in, and forgets those who leave the line', async () => {
    const limit = new Limit(1);
    const release = await limit.acquire();
    const abort = new AbortController();
    const waiting = limit.acquire(abort.signal);
    const next = limit.acquire();
    abort.abort();
    await expect(waiting).rejects.toThrow();
    expect(limit.waiting).toBe(1);
    release();
    release();
    (await next)();
    expect(limit.waiting).toBe(0);
});

describe('thumbnail cache', () => {
    const key = (n: number) => `${n.toString(16).padStart(64, '0')}-320`;

    test('drops the least recently used, and survives a restart', async () => {
        const folder = join(root, 'cache');
        const cache = await ThumbCache.open(folder, 1000);
        for (const n of [1, 2, 3]) await cache.put(key(n), new Uint8Array(300));
        await cache.get(key(1));
        await cache.put(key(4), new Uint8Array(300));
        expect(cache.usage).toMatchObject({ files: 3, bytes: 900 });
        expect(await cache.get(key(2))).toBeNull();
        expect(await cache.get(key(1))).toHaveLength(300);
        cache.setDimensions('f'.repeat(64), { width: 3, height: 2 });

        const again = await ThumbCache.open(folder, 1000);
        expect(again.usage.bytes).toBe(900);
        expect(again.dimensions('f'.repeat(64))).toEqual({ width: 3, height: 2 });
    });

    test('accepts nothing but its own keys', async () => {
        const cache = await ThumbCache.open(join(root, 'cache2'), 1000);
        await expect(cache.put('../../x', new Uint8Array(1))).rejects.toThrow();
        await expect(cache.get('../../x')).rejects.toThrow();
    });
});
