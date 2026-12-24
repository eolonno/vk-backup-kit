/**
 * Whether a request that changes something was sent by a page of this site.
 *
 * Browsers add the saved login to requests from other websites too, so the login is not enough.
 */
export function sameOrigin(headers: Headers): boolean {
    // Browsers send this over HTTPS and on localhost only. It is also right behind a proxy.
    const site = headers.get('Sec-Fetch-Site');
    if (site) return site === 'same-origin';
    const origin = headers.get('Origin');
    const host = headers.get('Host');
    if (!origin || !host || !URL.canParse(origin)) return false;
    const { protocol, host: from } = new URL(origin);
    return URL.canParse(`${protocol}//${host}`) && new URL(`${protocol}//${host}`).host === from;
}
