import sharp from 'sharp';
import type { Dimensions } from '../db/rows.ts';
import { NotFound } from '../errors.ts';
import { Limit } from '../storage/limit.ts';

sharp.cache(false);
sharp.concurrency(2);

const MAX_PIXELS = 100_000_000;
/** A progressive JPEG is decoded as a whole, which takes about 3 MB per million pixels. */
const LARGE_PIXELS = 16_000_000;
/** Interlaced ones are decoded as a whole as well, and take about 10 MB per million pixels. */
const MAX_PIXELS_16_BIT = 40_000_000;
const large = new Limit(1);

/** A WebP that fits into `size` pixels, upright, and the size of the original. */
export async function renderThumbnail(
    data: Uint8Array,
    size: number,
): Promise<{ data: Uint8Array<ArrayBuffer>; original: Dimensions }> {
    try {
        const image = sharp(data, { limitInputPixels: MAX_PIXELS, failOn: 'error' });
        const { width, height, depth, orientation = 1 } = await image.metadata();
        if (depth === 'ushort' && width * height > MAX_PIXELS_16_BIT) throw new Error('too large');
        const render = () =>
            image
                .rotate()
                .resize(size, size, { fit: 'inside', withoutEnlargement: true })
                .webp({ quality: 80 })
                .toBuffer();
        const output = await (width * height > LARGE_PIXELS ? large.run(render) : render());
        return {
            data: new Uint8Array(output),
            original: orientation >= 5 ? { width: height, height: width } : { width, height },
        };
    } catch {
        throw new NotFound('no thumbnail: not a readable image');
    }
}
