/** Only one recording plays at a time. */
class NowPlaying {
    #current: HTMLMediaElement | null = null;

    start(element: HTMLMediaElement): void {
        if (this.#current !== element) this.#current?.pause();
        this.#current = element;
    }
}

export const nowPlaying = new NowPlaying();
