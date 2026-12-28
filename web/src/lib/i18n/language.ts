export const LANGUAGES = ['en', 'ru'] as const;
export type Language = (typeof LANGUAGES)[number];

/** What each language calls itself. */
export const LANGUAGE_NAMES: Record<Language, string> = { en: 'English', ru: 'Русский' };

/** Formats of dates and numbers. */
export const LOCALES: Record<Language, string> = { en: 'en-GB', ru: 'ru-RU' };

export const LANGUAGE_COOKIE = 'vkbackup.lang';

export const isLanguage = (value: unknown): value is Language =>
    (LANGUAGES as readonly unknown[]).includes(value);

/**
 * In the browser, the language in which the server wrote the page. Read once, because translation
 * tools change the attribute later.
 */
const written = typeof document === 'undefined' ? null : document.documentElement.lang;
let source: () => Language = () => (isLanguage(written) ? written : 'en');

export const language = (): Language => source();

/** The server answers several visitors at once, so there it depends on the request. */
export function setLanguageSource(next: () => Language): void {
    source = next;
}

/** Remembers the choice and loads the page again, because the server writes it too. */
export function chooseLanguage(next: Language): void {
    document.cookie = `${LANGUAGE_COOKIE}=${next}; Path=/; Max-Age=31536000; SameSite=Lax`;
    location.reload();
}
