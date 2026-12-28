/**
 * Something that is built from settings, and built again when they change. If the new settings are
 * wrong, the present one stays, because a mistake in the file must not take the site down.
 */
export class Live<S, T> {
    #current: Promise<T> | null = null;
    #stamp = '';
    #settings = '';

    constructor(
        private readonly source: {
            /** Cheap, because it is asked at every request. */
            stamp: () => string;
            read: () => S;
            /** `present` is what is replaced. It is still in use until the new one is ready. */
            build: (settings: S, present: T | null) => Promise<T>;
            /** Called with the error if the new settings are not used. */
            refused: (error: unknown) => void;
        },
    ) {}

    get(): Promise<T> {
        const stamp = this.source.stamp(); // before reading, so that a later change is seen
        if (this.#current && stamp === this.#stamp) return this.#current;
        const before = this.#current;
        this.#stamp = stamp;
        this.#current = before ? this.#next(before) : this.#first();
        return this.#current;
    }

    async #first(): Promise<T> {
        const settings = this.source.read();
        this.#settings = JSON.stringify(settings);
        return this.source.build(settings, null);
    }

    async #next(before: Promise<T>): Promise<T> {
        const present = await before;
        const known = this.#settings;
        try {
            const settings = this.source.read();
            const text = JSON.stringify(settings);
            if (text === known) return present; // such as a new schedule, which is not used here
            this.#settings = text;
            return await this.source.build(settings, present);
        } catch (error) {
            this.#settings = known;
            this.source.refused(error);
            return present;
        }
    }
}
