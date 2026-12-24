/** Letters and a color that always stay the same for a chat or person. */
export function initials(name: string): string {
    const words = name.match(/[\p{L}\p{N}]+/gu) ?? [];
    const letters = words.length > 1 ? [words[0]!, words[1]!] : (words.slice(0, 1) as string[]);
    return letters.map((word) => [...word][0]!.toUpperCase()).join('') || '#';
}

const HUES = [12, 40, 70, 110, 150, 185, 220, 255, 295, 335];

export function hue(id: number): number {
    // Consecutive ids should not get neighbouring colors.
    let mixed = Math.imul(Math.abs(id) | 0, 2654435761);
    mixed = Math.imul(mixed ^ (mixed >>> 15), 2246822519);
    return HUES[((mixed ^ (mixed >>> 13)) >>> 0) % HUES.length]!;
}
