import { defineParams } from '@sveltejs/kit/params';
import { SECTIONS } from './lib/types/api.ts';

export const params = defineParams({
    chat: (value) => (/^-?\d{1,15}$/.test(value) ? Number(value) : undefined),
    person: (value) => (/^-?\d{1,15}$/.test(value) ? Number(value) : undefined),
    section: (value) => SECTIONS.find((id) => id === value),
    sha256: (value) => (/^[0-9a-f]{64}$/.test(value) ? value : undefined),
    slug: (value) => (/^[a-z][a-z0-9-]*$/.test(value) ? value : undefined),
});
