import sharp from 'sharp';
import type { Dimensions } from '../db/rows.ts';
import { NotFound } from '../errors.ts';

sharp.cache(false);
sharp.concurrency(2);

const MAX_PIXELS = 100_000_000;

/** A WebP that fits into `size` pixels, upright, and the size of the original. */
export async function renderThumbnail(
    data: Uint8Array,
    size: number,
): Promise<{ data: Uint8Array<ArrayBuffer>; original: Dimensions }> {
    try {
        const image = sharp(data, { limitInputPixels: MAX_PIXELS, failOn: 'error' });
        const { width, height, orientation = 1 } = await image.metadata();
        const output = await image
            .rotate()
            .resize(size, size, { fit: 'inside', withoutEnlargement: true })
            .webp({ quality: 80 })
            .toBuffer();
        return {
            data: new Uint8Array(output),
            original: orientation >= 5 ? { width: height, height: width } : { width, height },
        };
    } catch {
        throw new NotFound('no thumbnail: not a readable image');
    }
}
