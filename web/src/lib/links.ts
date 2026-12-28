import { resolve } from '$app/paths';

const withBase = resolve as (path: string) => string;

/**
 * The address of a page, file or API route of this site, such as `/chats/1?m=2`.
 *
 * The site can be hosted under any path, such as `example.org/backup/`, and neither the build nor
 * the server knows it. So this is relative to the open page while the server renders, and starts
 * with the real path in the browser. Never write `href="/..."` or `fetch('/...')` without it, and
 * compare `page.route.id` instead of addresses.
 */
export const link = (path: `/${string}`): string => withBase(path.slice(1));
