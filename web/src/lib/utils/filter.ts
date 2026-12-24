const fold = (text: string) => text.toLowerCase().replaceAll('ё', 'е');

/** Matches names that contain every word of `text`. */
export function matcher(text: string): (name: string) => boolean {
    const words = fold(text).split(/\s+/).filter(Boolean);
    return (name) => {
        if (!words.length) return true;
        const folded = fold(name);
        return words.every((word) => folded.includes(word));
    };
}
