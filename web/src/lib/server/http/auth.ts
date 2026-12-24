import { createHash, timingSafeEqual } from 'node:crypto';
import { isIP } from 'node:net';

export interface Login {
    user: string;
    password: string;
}

const digest = (text: string) => createHash('sha256').update(text).digest();

export function loginMatches(header: string | null, login: Login): boolean {
    const [scheme, value = ''] = (header ?? '').split(' ');
    if (scheme?.toLowerCase() !== 'basic') return false;
    const given = Buffer.from(value, 'base64').toString();
    return timingSafeEqual(digest(given), digest(`${login.user}:${login.password}`));
}

/** One client can use every address of its IPv6 network, so these count together. */
export function clientKey(address: string): string {
    const plain = address.replace(/%.*$/, '').replace(/^::ffff:(?=\d+\.)/i, '');
    if (isIP(plain) !== 6) return plain;
    // `URL` writes every spelling of an address in the same way. Bun refuses a few valid ones.
    if (!URL.canParse(`http://[${plain}]`)) return plain;
    const [head = [], tail = []] = new URL(`http://[${plain}]`).hostname
        .slice(1, -1)
        .split('::')
        .map((part) => part.split(':').filter(Boolean));
    const zeros = Array<string>(Math.max(0, 8 - head.length - tail.length)).fill('0');
    return [...head, ...zeros, ...tail].slice(0, 4).join(':');
}

export interface GuardOptions {
    limit?: number;
    blockMs?: number;
    /** Addresses to remember, so that many of them cannot fill the memory. */
    clients?: number;
    now?: () => number;
}

/**
 * After `limit` different wrong logins, an address has to wait, also with the right one.
 * The small viewer has the same rules, see `src/vkbackup/viewer/login.py`.
 */
export class LoginGuard {
    readonly #limit: number;
    readonly #blockMs: number;
    readonly #clients: number;
    readonly #now: () => number;
    /** The oldest first. */
    readonly #failures = new Map<string, { until: number; guesses: Set<string> }>();

    constructor(options: GuardOptions = {}) {
        this.#limit = options.limit ?? 10;
        this.#blockMs = options.blockMs ?? 60_000;
        this.#clients = options.clients ?? 1000;
        this.#now = options.now ?? (() => performance.now());
    }

    check(
        address: string,
        header: string | null,
        login: Login,
    ): 'ok' | 'wrong' | { retryAfter: number } {
        const client = clientKey(address);
        const now = this.#now();
        let failures = this.#failures.get(client);
        if (failures && now >= failures.until) {
            this.#failures.delete(client);
            failures = undefined;
        }
        if (failures && failures.guesses.size >= this.#limit)
            return { retryAfter: Math.ceil((failures.until - now) / 1000) };
        if (loginMatches(header, login)) return 'ok';
        // Browsers ask without one first.
        if (header) {
            failures ??= { until: 0, guesses: new Set() };
            const guess = digest(header).toString('base64');
            // A program with an old password repeats it, which is no guessing.
            if (failures.guesses.has(guess)) return 'wrong';
            failures.guesses.add(guess);
            failures.until = now + this.#blockMs;
            this.#failures.delete(client);
            this.#failures.set(client, failures);
            if (this.#failures.size > this.#clients)
                this.#failures.delete(this.#failures.keys().next().value!);
        }
        return 'wrong';
    }
}
