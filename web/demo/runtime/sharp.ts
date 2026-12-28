/** All thumbnails are made when the demo is built. */
export default function sharp(): never {
    throw new Error('no thumbnails can be made here');
}
sharp.cache = (): void => {};
sharp.concurrency = (): void => {};
