/**
 * Random numbers that are the same in every build. Each part of the data has a generator of its
 * own, named by a text, so that a change in one chat does not move everything else.
 */
export class Random {
    #state: number;

    constructor(name: string) {
        // FNV-1a
        let hash = 0x811c9dc5;
        for (const char of name) hash = Math.imul(hash ^ char.codePointAt(0)!, 0x01000193);
        // Names that differ only at the end must not begin with similar numbers.
        hash = Math.imul(hash ^ (hash >>> 16), 0x85ebca6b);
        hash = Math.imul(hash ^ (hash >>> 13), 0xc2b2ae35);
        this.#state = (hash ^ (hash >>> 16)) >>> 0;
    }

    /** From 0 to 1, without 1 (mulberry32). */
    next(): number {
        this.#state = (this.#state + 0x6d2b79f5) >>> 0;
        let t = this.#state;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32;
    }

    between(low: number, high: number): number {
        return low + this.next() * (high - low);
    }

    /** A whole number, both ends included. */
    int(low: number, high: number): number {
        return Math.floor(this.between(low, high + 1));
    }

    chance(share: number): boolean {
        return this.next() < share;
    }

    pick<T>(list: readonly T[]): T {
        if (!list.length) throw new Error('nothing to pick from');
        return list[Math.floor(this.next() * list.length)]!;
    }

    weighted<T>(list: readonly T[], weight: (item: T, index: number) => number): T {
        const weights = list.map(weight);
        let left = this.next() * weights.reduce((a, b) => a + b, 0);
        for (const [i, item] of list.entries()) if ((left -= weights[i]!) < 0) return item;
        return list.at(-1)!;
    }

    shuffle<T>(list: readonly T[]): T[] {
        const copy = [...list];
        for (let i = copy.length - 1; i > 0; i--) {
            const j = this.int(0, i);
            [copy[i], copy[j]] = [copy[j]!, copy[i]!];
        }
        return copy;
    }

    /** Around 1, seldom far from it. */
    spread(sigma: number): number {
        const normal =
            Math.sqrt(-2 * Math.log(1 - this.next())) * Math.cos(2 * Math.PI * this.next());
        return Math.exp(normal * sigma);
    }

    /** Letters and digits, for made-up addresses. */
    token(length: number): string {
        const signs = 'abcdefghijkmnpqrstuvwxyz23456789';
        return Array.from({ length }, () => signs[Math.floor(this.next() * signs.length)]).join('');
    }
}
