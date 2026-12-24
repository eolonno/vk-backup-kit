export const LEVELS = ['debug', 'info', 'warn', 'error', 'silent'] as const;
export type Level = (typeof LEVELS)[number];
type Fields = Record<string, unknown>;

let threshold = LEVELS.indexOf('info');

export function setLevel(level: Level): void {
    threshold = LEVELS.indexOf(level);
}

/** Links in error messages can carry credentials or signed parameters. */
export function redact(text: string): string {
    return text
        .replace(/\b([a-z][a-z0-9+.-]*:\/\/)[^\s/@]*@/gi, '$1***@')
        .replace(/(https?:\/\/[^\s?"']+)\?[^\s"']*/gi, '$1?***')
        .replace(
            /([\w-]*(?:pass|token|secret|key|authorization)[\w-]*|\buser)(["']?\s*[=:]\s*)\S+/gi,
            '$1$2***',
        );
}

/** The cause only by its code or kind: its text can hold the path of a socket. */
function causeOf({ cause }: Error): string | undefined {
    if (!(cause instanceof Error)) return undefined;
    const { code } = cause as { code?: unknown };
    return typeof code === 'string' && /^\w+$/.test(code) ? code : cause.name;
}

export function describeError(error: unknown): Fields {
    if (!(error instanceof Error)) return { message: redact(String(error)) };
    return {
        name: error.name,
        message: redact(error.message),
        cause: causeOf(error),
        stack: error.stack ? redact(error.stack) : undefined,
    };
}

function write(level: Level, message: string, { error, ...fields }: Fields = {}): void {
    if (LEVELS.indexOf(level) < threshold) return;
    const entry = { time: new Date().toISOString(), level, message, ...fields };
    const line = JSON.stringify(
        error === undefined ? entry : { ...entry, error: describeError(error) },
    );
    process[level === 'error' || level === 'warn' ? 'stderr' : 'stdout'].write(`${line}\n`);
}

/** One JSON object per line. */
export const log = {
    debug: (message: string, fields?: Fields) => write('debug', message, fields),
    info: (message: string, fields?: Fields) => write('info', message, fields),
    warn: (message: string, fields?: Fields) => write('warn', message, fields),
    error: (message: string, fields?: Fields) => write('error', message, fields),
};
