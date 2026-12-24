import { handle, problem } from '#lib/server/http/api.ts';
import {
    contentType,
    etagMatches,
    FILE_CSP,
    IMMUTABLE,
    parseRange,
} from '#lib/server/http/file.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = handle(async (event, app) => {
    const { params, request, url } = event;
    const { file, source } = await app.media.source(params.sha256);
    const etag = `"${source.etag}"`;
    const headers = new Headers({
        ETag: etag,
        'Cache-Control': IMMUTABLE,
        'Content-Security-Policy': FILE_CSP,
    });
    if (etagMatches(request.headers.get('If-None-Match'), etag))
        return new Response(null, { status: 304, headers });

    const ifRange = request.headers.get('If-Range');
    const wanted = ifRange && ifRange !== etag ? null : request.headers.get('Range');
    const part = parseRange(wanted, source.size);
    if (part === 'invalid')
        return problem(416, 'range outside the file', event, {
            'Content-Range': `bytes */${source.size}`,
        });
    const range = part ?? { start: 0, length: source.size };

    const { type, inline } = contentType(file.mediaType, file.ext);
    const disposition = inline && !url.searchParams.has('download') ? 'inline' : 'attachment';
    const name = `${file.sha256.slice(0, 16)}.${file.ext.replace(/[^a-z0-9]/g, '') || 'bin'}`;
    headers.set('Content-Type', type);
    headers.set('Content-Disposition', `${disposition}; filename="${name}"`);
    headers.set('Accept-Ranges', 'bytes');
    headers.set('Content-Length', String(range.length));
    if (part)
        headers.set(
            'Content-Range',
            `bytes ${part.start}-${part.start + part.length - 1}/${source.size}`,
        );
    const body =
        request.method === 'HEAD' || !range.length
            ? null
            : await app.media.open(source, range, request.signal);
    return new Response(body, { status: part ? 206 : 200, headers });
});
