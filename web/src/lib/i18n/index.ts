import { en, type Messages } from './en.ts';

/**
 * All texts of the interface. To add a language, translate `en.ts` into a file of the same type
 * and choose between them here; `LOCALE` in `format.ts` sets the format of dates and numbers.
 */
export const t: Messages = en;
export * from './format.ts';
