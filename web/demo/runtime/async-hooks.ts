/**
 * `AsyncLocalStorage` for a server that handles one request after the other, see `env.ts`: what the
 * last request has set stays there until the next one.
 */
export class AsyncLocalStorage<T> {
    #store: T | undefined;

    run<R>(store: T, work: () => R): R {
        this.#store = store;
        return work();
    }

    getStore(): T | undefined {
        return this.#store;
    }
}
