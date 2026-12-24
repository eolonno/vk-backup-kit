import { isIP } from 'node:net';

/**
 * Whether the address in the browser is one of ours.
 *
 * Another website can point its own name to this server (DNS rebinding) and would then be allowed
 * to read the replies. It cannot do that with an IP address or a name without a dot.
 */
export function hostAllowed(header: string | null, names: readonly string[]): boolean {
    const host = (header ?? '')
        .replace(/:\d*$/, '')
        .replace(/^\[|\]$/g, '')
        .replace(/\.$/, '')
        .toLowerCase();
    return (
        !host.includes('.') || host.endsWith('.localhost') || names.includes(host) || isIP(host) > 0
    );
}
