import type { ArchiveLoader } from '#lib/server/features.ts';
import type { Category, Reason } from '#lib/types/api.ts';
import type { FileCount, MediaCount } from '#lib/server/repositories/snapshot.ts';

export interface CategoryCoverage {
    category: Category;
    total: number;
    stored: number;
    /** Not in VK's archive at all, so no backup could have it. */
    notInExport: number;
    /** Lost or still to do. */
    missing: number;
}

export interface CoverageData {
    total: number;
    stored: number;
    notInExport: number;
    missing: number;
    categories: CategoryCoverage[];
    /** Most frequent first; without those that the export does not include. */
    reasons: {
        reason: Reason;
        count: number;
        categories: { category: Category; count: number }[];
    }[];
    files: FileCount[];
}

export function summarize(counts: Iterable<MediaCount>): Omit<CoverageData, 'files'> {
    const categories = new Map<Category, CategoryCoverage>();
    const reasons = new Map<Reason, Map<Category, number>>();
    const sum = { total: 0, stored: 0, notInExport: 0, missing: 0 };
    for (const { category, reason, count } of counts) {
        let row = categories.get(category);
        if (!row) {
            row = { category, total: 0, stored: 0, notInExport: 0, missing: 0 };
            categories.set(category, row);
        }
        const part =
            reason === null ? 'stored' : reason === 'not_in_export' ? 'notInExport' : 'missing';
        for (const target of [row, sum]) {
            target.total += count;
            target[part] += count;
        }
        if (part !== 'missing') continue;
        const byCategory = reasons.get(reason!) ?? new Map<Category, number>();
        byCategory.set(category, (byCategory.get(category) ?? 0) + count);
        reasons.set(reason!, byCategory);
    }
    const descending = <T extends { count: number }>(a: T, b: T) => b.count - a.count;
    return {
        ...sum,
        categories: [...categories.values()].sort((a, b) => b.total - a.total),
        reasons: [...reasons]
            .map(([reason, byCategory]) => {
                const parts = [...byCategory].map(([category, count]) => ({ category, count }));
                return {
                    reason,
                    count: parts.reduce((total, part) => total + part.count, 0),
                    categories: parts.sort(descending),
                };
            })
            .sort(descending),
    };
}

export const load: ArchiveLoader<CoverageData> = ({ snapshot }) => ({
    ...summarize(snapshot.chats.flatMap((chat) => [...chat.media.values()])),
    files: snapshot.files.toSorted((a, b) => b.bytes - a.bytes),
});
