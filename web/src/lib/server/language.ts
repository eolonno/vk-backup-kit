import { AsyncLocalStorage } from 'node:async_hooks';
import {
    isLanguage,
    LANGUAGE_COOKIE,
    setLanguageSource,
    type Language,
} from '#lib/i18n/language.ts';

const current = new AsyncLocalStorage<Language>();
setLanguageSource(() => current.getStore() ?? 'en');

/** Everything that `work` does, also later, sees the texts of this language. */
export const inLanguage = <T>(language: Language, work: () => T): T => current.run(language, work);

/** The choice of the visitor, or else the first known language of the browser. */
export function languageOf(cookie: string | undefined, accepted: string | null): Language {
    if (isLanguage(cookie)) return cookie;
    const wanted = (accepted ?? '')
        .split(',')
        .map((entry) => {
            const [tag = '', ...options] = entry.trim().toLowerCase().split(';');
            const weight = options.map((o) => /^\s*q=([\d.]+)\s*$/.exec(o)?.[1]).find(Boolean);
            return { language: tag.split('-')[0], weight: weight ? Number(weight) : 1 };
        })
        .filter(({ weight }) => weight > 0)
        .sort((a, b) => b.weight - a.weight);
    return wanted.map((entry) => entry.language).find(isLanguage) ?? 'en';
}

export const languageOfRequest = (event: {
    cookies: { get(name: string): string | undefined };
    request: Request;
}): Language =>
    languageOf(event.cookies.get(LANGUAGE_COOKIE), event.request.headers.get('Accept-Language'));
