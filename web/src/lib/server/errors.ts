/** Errors with a meaning for the client. Everything else becomes a plain 500. */
export class AppError extends Error {
    constructor(
        readonly status: number,
        message: string,
        options?: ErrorOptions,
    ) {
        super(message, options);
        this.name = new.target.name;
    }
}

export class BadRequest extends AppError {
    constructor(message: string) {
        super(400, message);
    }
}

export class NotFound extends AppError {
    constructor(message: string) {
        super(404, message);
    }
}

export class StorageError extends AppError {
    constructor(message: string, options?: ErrorOptions) {
        super(502, message, options);
    }
}

/** `vkbackup worker` is not running, or answers something unexpected. */
export class WorkerError extends AppError {
    constructor(cause: unknown) {
        super(502, 'the worker does not answer', { cause });
    }
}

/** The worker refused a setting. `detail` is the key or the reason, without any password. */
export class SettingsError extends AppError {
    constructor(
        code: string,
        readonly detail: string,
    ) {
        super(422, code);
    }
}

/** Too many transfers at once. */
export class Busy extends AppError {
    constructor() {
        super(503, 'too many transfers at once');
    }
}

/** The catalog is missing, broken or has another schema. The message is for the operator. */
export class CatalogError extends AppError {
    constructor(message: string, options?: ErrorOptions) {
        super(503, message, options);
    }
}

export class ConfigError extends Error {
    override name = 'ConfigError';
}

export function isAbort(error: unknown): boolean {
    return error instanceof Error && error.name === 'AbortError';
}
