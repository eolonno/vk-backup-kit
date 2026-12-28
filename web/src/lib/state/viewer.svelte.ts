import { goto } from '$app/navigation';
import { page } from '$app/state';
import { query } from '#lib/api.ts';

/**
 * The open picture is part of the address (`?view=<attachment>`), so that it can be shared and
 * the back button closes it. The page behind it stays as it is.
 */
export class Viewer {
    #pushed = false;

    get current(): number {
        return page.state.view ?? (Number(page.url.searchParams.get('view')) || 0);
    }

    href = (id: number): string => {
        const params = Object.fromEntries(page.url.searchParams);
        // Relative, because the server may not know the whole path, see `links.ts`.
        return page.url.pathname.split('/').at(-1) + query({ ...params, view: id || null });
    };

    open = (id: number, event: MouseEvent): void => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.button) return;
        event.preventDefault();
        this.#pushed = true;
        void goto(this.href(id), { shallow: true, state: { view: id } });
    };

    move = (id: number): void => {
        void goto(this.href(id), { shallow: true, replace: true, state: { view: id } });
    };

    close = (): void => {
        if (this.#pushed) history.back();
        else void goto(this.href(0), { shallow: true, replace: true, state: { view: 0 } });
        this.#pushed = false;
    };
}
