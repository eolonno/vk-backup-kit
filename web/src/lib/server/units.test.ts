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
import { hostAllowed } from './http/host.ts';
import { contentType, etagMatches, parseRange } from './http/file.ts';
import {
    archiveFilter,
    mediaKinds,
    messagePosition,
    peopleFilter,
    searchFilter,
} from './http/params.ts';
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
            logLevel: 'info',
        });
    });

    test('names every wrong variable, but not its value', () => {
        const read = () =>
            parseConfig({
                VKBACKUP_STORAGE_BACKEND: 'rclone',
                VKBACKUP_RCLONE_REMOTE: 'hunter2',
                VKBACKUP_TIMEZONE: 'Mars/Base',
            });
        expect(read).toThrow('VKBACKUP_TIMEZONE');
        expect(read).not.toThrow('hunter2');
        expect(() =>
            parseConfig({ VKBACKUP_STORAGE_BACKEND: 'rclone', VKBACKUP_RCLONE_REMOTE: '--x:' }),
        ).toThrow('VKBACKUP_RCLONE_REMOTE');
    });

    test('does not ignore a login from an older version', () => {
        // Otherwise an update would open the site to everyone without a word.
        for (const name of ['VKBACKUP_VIEWER_USER', 'VKBACKUP_VIEWER_PASSWORD']) {
            const read = () => parseConfig({ ...local, [name]: 'hunter2' });
            expect(read).toThrow(`${name}: the login was removed`);
            expect(read).not.toThrow('hunter2');
        }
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

    test('foreign host names', () => {
        const names = parseConfig({
            VKBACKUP_LOCAL_ROOT: '/backup',
            VKBACKUP_VIEWER_ALLOWED_HOSTS: 'VK.example.org, nas.local',
        }).allowedHosts;
        for (const host of [
            '127.0.0.1:80',
            '[::1]:80',
            'nas:80',
            'nas.local',
            'VK.Example.org.',
            'app.localhost:80',
        ])
            expect(hostAllowed(host, names), host).toBe(true);
        for (const host of ['evil.example', '127.0.0.1.evil.example:80', 'evil.notlocalhost'])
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

    test('every call gets the config file and the extra arguments', async () => {
        const seen = join(root, 'arguments.txt');
        const recorder = join(root, 'rclone-recorder');
        writeFileSync(recorder, `#!/bin/sh\necho "$@" >> '${seen}'\nprintf '{"Size": 10}'\n`);
        chmodSync(recorder, 0o755);
        const custom = new RcloneStorage({
            remote: 'remote:',
            binary: recorder,
            configFile: '/r.conf',
            extraArgs: ['--bwlimit', '2M'],
        });
        await custom.stat('a.txt');
        await read(custom.read('a.txt', { start: 0, length: 12 }));
        const calls = (await Bun.file(seen).text()).trim().split('\n');
        expect(calls).toHaveLength(2);
        expect(calls[0]).toStartWith('--config /r.conf --bwlimit 2M lsjson ');
        expect(calls[1]).toStartWith('--config /r.conf --bwlimit 2M cat ');
    });

    test('errors do not repeat what may be a password', async () => {
        const echo = join(root, 'rclone-echo');
        writeFileSync(echo, '#!/bin/sh\necho "bad: $*" | tr -d "\\042" >&2\nexit 1\n');
        chmodSync(echo, 0o755);
        const failing = [
            { remote: 'r:', binary: echo, extraArgs: ['--header', 'Authorization hunter2'] },
            { remote: 'r:', binary: echo, extraArgs: ['--bwlimit=hunter2'] },
            { remote: 'r:', binary: echo, extraArgs: ['--x', 'https://host/hunter2/a'] },
            { remote: 'nc,pass="a hunter2":VK', binary: echo },
            { remote: 'r:', binary: 'rclone --password-command=hunter2' },
        ];
        for (const options of failing) {
            const error = await new RcloneStorage(options).stat('a.txt').catch((e: Error) => e);
            expect(error).toBeInstanceOf(Error);
            expect((error as Error).message).not.toContain('hunter2');
        }
    });

    test('errors that rclone writes in its own way do not repeat a password either', async () => {
        const said = join(root, 'said.txt');
        const says = join(root, 'rclone-says');
        writeFileSync(says, `#!/bin/sh\ncat '${said}' >&2\nexit 1\n`);
        chmodSync(says, 0o755);
        for (const [remote, extraArgs, message, secret] of [
            // Too short for a search, or escaped: only the name of the option gives them away
            ['nc,pass=zq7:VK', [], 'bad config pass=zq7', 'zq7'],
            ['nc,secret_access_key=zq7:VK', [], 'bad secret_access_key=zq7', 'zq7'],
            ['nc,pass="hun\\ter2":VK', [], 'bad pass=\\"hun\\\\ter2\\"', 'ter2'],
            ['r:', ['--x', 'http://zq7@host/a'], 'dial http://zq7@host/a', 'zq7'],
            ['r:', ['--bwlimit', '-hunter2'], 'bad value -hunter2', 'hunter2'],
        ] as const) {
            writeFileSync(said, `${message}\n`);
            const storage = new RcloneStorage({ remote, binary: says, extraArgs: [...extraArgs] });
            const error = await storage.stat('a.txt').catch((e: Error) => e);
            expect((error as Error).message).toContain('exit 1');
            expect((error as Error).message, message).not.toContain(secret);
        }
    });

    test('normal errors stay readable, and the program is named', async () => {
        const says = join(root, 'rclone-normal');
        writeFileSync(
            says,
            '#!/bin/sh\necho "couldn\'t connect: connection refused" >&2\nexit 1\n',
        );
        chmodSync(says, 0o755);
        const extraArgs = ['--bwlimit', '2M', '--config-dir=/a'];
        const refused = new RcloneStorage({ remote: 'r:', binary: says, extraArgs });
        await expect(refused.stat('a.txt')).rejects.toThrow("couldn't connect: connection refused");
        const missing = new RcloneStorage({ remote: 'r:', binary: '/no/rclone' });
        await expect(missing.stat('a.txt')).rejects.toThrow('cannot start /no/rclone;');
    });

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

test('the filter of the people list', () => {
    const filter = (text: string) => peopleFilter(new URLSearchParams(text));
    expect(filter('')).toEqual({ text: '', kind: 'all', page: 1 });
    expect(filter('q=a&kind=friends&page=2')).toEqual({ text: 'a', kind: 'friends', page: 2 });
    for (const wrong of ['kind=x', 'page=0', 'page=-1', 'page=1.5', `q=${'a'.repeat(201)}`])
        expect(() => filter(wrong)).toThrow();
});

test('the filter of an archive section', () => {
    const filter = (text: string) => archiveFilter(new URLSearchParams(text));
    expect(filter('')).toEqual({ text: '', group: undefined, old: false, page: 1 });
    expect(filter('q=a&group=photo&old=1&page=2')).toEqual({
        text: 'a',
        group: 'photo',
        old: true,
        page: 2,
    });
    for (const wrong of ['page=0', 'page=x', `q=${'a'.repeat(201)}`, `group=${'a'.repeat(301)}`])
        expect(() => filter(wrong)).toThrow();
    // A group is part of a file name, which can have 255 characters.
    expect(filter(`group=${'a'.repeat(255)}`).group).toHaveLength(255);
});
