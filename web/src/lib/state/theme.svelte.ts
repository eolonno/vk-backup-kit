export type Theme = 'light' | 'dark';

const KEY = 'vkbackup.theme';

/** `app.html` sets the class before the first paint; this keeps it up to date afterwards. */
class ThemeState {
    current = $state<Theme | null>(null);

    start(): () => void {
        const system = matchMedia('(prefers-color-scheme: dark)');
        const follow = () => {
            const chosen = this.#stored();
            this.#apply(chosen ?? (system.matches ? 'dark' : 'light'));
        };
        follow();
        system.addEventListener('change', follow);
        addEventListener('storage', follow); // changed in another tab
        return () => {
            system.removeEventListener('change', follow);
            removeEventListener('storage', follow);
        };
    }

    choose(theme: Theme): void {
        try {
            localStorage.setItem(KEY, theme);
        } catch {
            // Without storage, the choice lasts until the page is closed.
        }
        this.#apply(theme);
    }

    #stored(): Theme | null {
        try {
            const value = localStorage.getItem(KEY);
            return value === 'light' || value === 'dark' ? value : null;
        } catch {
            return null;
        }
    }

    #apply(theme: Theme): void {
        document.documentElement.classList.toggle('dark', theme === 'dark');
        this.current = theme;
    }
}

export const theme = new ThemeState();
