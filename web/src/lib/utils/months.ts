export interface MonthGroup<T> {
    /** `YYYY-MM`, or empty for things without a date. The newest month is `to`. */
    from: string;
    to: string;
    items: T[];
}

/**
 * Groups a list that is sorted from new to old. Months with few items share a heading with the
 * ones before them in the same year, so that quiet times do not leave rows almost empty.
 * More items at the end never change the groups before the last one.
 */
export function groupByMonth<T>(
    items: readonly T[],
    dateOf: (item: T) => string | null,
    enough = 6,
): MonthGroup<T>[] {
    const groups: MonthGroup<T>[] = [];
    for (const item of items) {
        const month = dateOf(item)?.slice(0, 7) ?? '';
        const last = groups.at(-1);
        const joins =
            last &&
            (last.from === month ||
                (last.items.length < enough && month && last.to.slice(0, 4) === month.slice(0, 4)));
        if (joins) {
            last.items.push(item);
            last.from = month;
        } else groups.push({ from: month, to: month, items: [item] });
    }
    return groups;
}
