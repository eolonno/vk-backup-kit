/** Lets at most `size` tasks run at once; the others wait in line. */
export class Limit {
    #free: number;
    readonly #waiting: (() => void)[] = [];

    constructor(size: number) {
        this.#free = size;
    }

    get waiting(): number {
        return this.#waiting.length;
    }

    /** Resolves to a function that gives the place back. Calling it twice does no harm. */
    async acquire(signal?: AbortSignal): Promise<() => void> {
        signal?.throwIfAborted();
        if (this.#free > 0) this.#free--;
        else
            await new Promise<void>((resolve, reject) => {
                const enter = () => {
                    signal?.removeEventListener('abort', leave);
                    resolve();
                };
                const leave = () => {
                    this.#waiting.splice(this.#waiting.indexOf(enter), 1);
                    reject(signal!.reason);
                };
                this.#waiting.push(enter);
                signal?.addEventListener('abort', leave, { once: true });
            });
        let held = true;
        return () => {
            if (!held) return;
            held = false;
            const next = this.#waiting.shift();
            if (next) next();
            else this.#free++;
        };
    }

    async run<T>(task: () => Promise<T>, signal?: AbortSignal): Promise<T> {
        const release = await this.acquire(signal);
        try {
            return await task();
        } finally {
            release();
        }
    }
}
