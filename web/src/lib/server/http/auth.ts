import { createHash, timingSafeEqual } from 'node:crypto';

const digest = (text: string) => createHash('sha256').update(text).digest();

export function loginMatches(
    header: string | null,
    login: { user: string; password: string },
): boolean {
    const [scheme, value = ''] = (header ?? '').split(' ');
    if (scheme?.toLowerCase() !== 'basic') return false;
    const given = Buffer.from(value, 'base64').toString();
    return timingSafeEqual(digest(given), digest(`${login.user}:${login.password}`));
}
