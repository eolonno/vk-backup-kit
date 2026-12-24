import { BadRequest } from '#lib/server/errors.ts';
import { handle } from '#lib/server/http/api.ts';
import { etagMatches, FILE_CSP, IMMUTABLE } from '#lib/server/http/file.ts';
import { integer } from '#lib/server/http/params.ts';
import { THUMB_SIZES } from '#lib/server/services/media.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = handle(async ({ params, request, url }, app) => {
    const wanted = integer(url.searchParams, 'size') ?? 320;
    const size = THUMB_SIZES.find((known) => known === wanted);
    if (!size) throw new BadRequest(`size: must be one of ${THUMB_SIZES.join(', ')}`);
    const etag = `"${params.sha256}-${size}"`;
    const headers = {
        ETag: etag,
        'Cache-Control': IMMUTABLE,
        'Content-Security-Policy': FILE_CSP,
    };
    if (etagMatches(request.headers.get('If-None-Match'), etag))
        return new Response(null, { status: 304, headers });
    const data = await app.media.thumbnail(params.sha256, size);
    return new Response(data, {
        headers: {
            ...headers,
            'Content-Type': 'image/webp',
            'Content-Length': String(data.byteLength),
        },
    });
});
