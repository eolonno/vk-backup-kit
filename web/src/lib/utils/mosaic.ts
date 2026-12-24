/**
 * Splits pictures into justified rows. Within a row all have the same height and together fill
 * the width, so each keeps its aspect ratio. Returns the number of pictures per row.
 */
export function mosaicRows(ratios: readonly number[], target = 2.4): number[] {
    const n = ratios.length;
    if (n <= 1) return n ? [1] : [];
    // best[i]: lowest cost for the first i pictures. The sum of the ratios of a row is its
    // width divided by its height.
    const best = new Array<number>(n + 1).fill(Infinity);
    const from = new Array<number>(n + 1).fill(0);
    best[0] = 0;
    for (let end = 1; end <= n; end++) {
        let sum = 0;
        for (let start = end - 1; start >= Math.max(0, end - 4); start--) {
            sum += clampRatio(ratios[start]!);
            // One large picture next to rows of small ones looks like the important one.
            const alone = n > 2 && end - start === 1 ? 0.5 : 0;
            const cost = best[start]! + Math.log(sum / target) ** 2 + alone;
            if (cost < best[end]!) {
                best[end] = cost;
                from[end] = start;
            }
        }
    }
    const rows: number[] = [];
    for (let end = n; end > 0; end = from[end]!) rows.unshift(end - from[end]!);
    return rows;
}

/** Panoramas and tall screenshots are cropped rather than shown as stripes. */
export function clampRatio(ratio: number): number {
    return Math.min(2.6, Math.max(0.5, ratio));
}

export function ratioOf(file: { width: number | null; height: number | null } | null): number {
    return file?.width && file.height ? file.width / file.height : 4 / 3;
}
