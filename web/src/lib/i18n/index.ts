import type { ChatKind } from '#lib/types/api.ts';
import { en, type Messages } from './en.ts';
import { language, type Language } from './language.ts';
import { ru } from './ru.ts';

const MESSAGES: Record<Language, Messages> = { en, ru };

/**
 * All texts of the interface, in the language of the page. On the server that is known only while a
 * request is answered: never read a text when a module is loaded.
 */
export const t: Messages = new Proxy(en, {
    get: (_, name) => MESSAGES[language()][name as keyof Messages],
});

/** `vkbackup index` names chats without a title in English. */
export function chatName({ title, kind }: { title: string; kind: ChatKind }): string {
    if (kind === 'self' && title === 'Saved Messages') return t.kinds.self;
    const id = /^chat (-?\d+)$/.exec(title)?.[1];
    return id ? t.chats.untitled(id) : title;
}

export * from './format.ts';
