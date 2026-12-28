import { person, type Gender } from './people.ts';
import type { Random } from './random.ts';
import { draw, WORDS } from './words.ts';

/**
 * Short conversations as plain text, because hundreds of them have to be written and read.
 *
 *     # m=6-8 wd=1-5 h=18-21 max=2
 *     - ты где{| сейчас}? я уже приехал[а]
 *     ~10
 *     + стою в пробке, буду через {min} минут @photo:city*2
 *
 * The first line has conditions: months, days of the week (1 is Monday), hours, dates (`from`,
 * `to`, `on`) with a time (`at`), how often per chat (`max`) and a weight (`w`).
 * A line starts with who writes: `+` the owner, `-` the other one, `1:` to `9:` any members of a
 * group, `name:` a certain one, `{one|two}:` one of them. `~10` is a pause of about ten minutes.
 * `{a|b}` is one of several wordings. In all `{=a|b}` of a conversation the same place is chosen,
 * so that the answer fits the question. `{dish}` is a word from `words.ts`, which stays the same
 * within a conversation (`{dish2}` is another one, `{dish:a}` another form of it).
 * `[а]` is for women who write, `[сам|сама]` has both forms; `<а>` is the same for the one who is
 * spoken to. In a block with `once` every line is a conversation of its own, with ` / ` between the
 * messages; they are used once each, and in this order. `⏎` begins a new line. Attachments follow at the end.
 */
export interface Script {
    id: string;
    lines: Line[];
    from: string;
    to: string;
    on: string | null;
    at: number | null;
    months: Set<number> | null;
    weekdays: Set<number> | null;
    hours: [number, number];
    max: number;
    weight: number;
    /** Name of the block with `once`. */
    once: string | null;
}

export interface Line {
    who: string;
    pause: number;
    /** With words to fill in, and attachments at the end. */
    text: string;
}

export interface Attached {
    kind: string;
    /** Such as the scene of a photo. */
    about: string;
    low: number;
    high: number;
    /** The same name gives the same file, also in another chat. */
    key: string | null;
}

/** A longer sentence that is said again looks odd, while a short answer does not. */
export const LONG = 15;

/** `11-2` goes over the end of the year. */
function range(value: string, last: number): Set<number> {
    const found = new Set<number>();
    for (const part of value.split(',')) {
        const [from, to = from] = part.split('-').map(Number) as [number, number?];
        for (let i = from; ; i = (i % last) + 1) {
            found.add(i);
            if (i === to) break;
            if (found.size > last) throw new Error(`bad range ${value}`);
        }
    }
    return found;
}

const ATTACHED = /\s*@([a-z]+)(?::([a-z]+))?(?:\*(\d+)(?:-(\d+))?)?(?:!([\w-]+))?$/;

/** Takes the attachments off the end of a text that is filled in. */
export function split(source: string): { text: string; attached: Attached[] } {
    let text = source.trim();
    const attached: Attached[] = [];
    for (let found; (found = ATTACHED.exec(text)); text = text.slice(0, found.index).trim()) {
        const low = Number(found[3] ?? 1);
        attached.unshift({
            kind: found[1]!,
            about: found[2] ?? '',
            low,
            high: Number(found[4] ?? low),
            key: found[5] ?? null,
        });
    }
    return { text, attached };
}

function parseLine(source: string, pause: number, id: string): Line {
    const match = /^(\+|-|(?:\w+|\{[\w|]+\}):)(?:\s+|$)(.*)$/.exec(source);
    if (!match) throw new Error(`${id}: cannot read "${source}"`);
    return {
        who: match[1]!.replace(/[{}:]/g, ''),
        pause,
        text: match[2]!.replace(/\s*⏎\s*/g, '\n'),
    };
}

/** Minutes of the pauses that have no number. */
const PAUSES: Record<string, number> = { '{num}': 5, '{min}': 11, '{big}': 32 };

export function parseScripts(name: string, source: string): Script[] {
    const blocks = source
        .split(/^#/m)
        .slice(1)
        .map((block) => block.split('\n').map((line) => line.trim()));
    return blocks.flatMap(([head, ...rest], i): Script[] => {
        const id = `${name}-${i + 1}`;
        const options = new Map(
            head!
                .split(' ')
                .filter(Boolean)
                .map((part) => part.split('=') as [string, string]),
        );
        const once = options.delete('once');
        const lines: Line[] = [];
        let pause = 0;
        for (const line of once ? [] : rest.filter(Boolean)) {
            if (line.startsWith('~')) pause = PAUSES[line.slice(1)] ?? Number(line.slice(1));
            else {
                lines.push(parseLine(line, pause, id));
                pause = 0;
            }
        }
        const take = (key: string) => {
            const value = options.get(key);
            options.delete(key);
            return value;
        };
        const on = take('on') ?? null;
        const [hour, minute] = (take('at') ?? '').split(':').map(Number);
        const hours = (take('h') ?? '10-22').split('-').map(Number);
        const [months, weekdays] = [take('m'), take('wd')];
        const script: Script = {
            id,
            lines,
            on,
            from: take('from') ?? '',
            to: take('to') ?? '9999',
            at: on ? hour! * 60 + minute! : null,
            months: months ? range(months, 12) : null,
            weekdays: weekdays ? range(weekdays, 7) : null,
            hours: [hours[0]!, hours[1]!],
            max: Number(take('max') ?? (on ? 1 : 99)),
            weight: Number(take('w') ?? 1),
            once: once ? id : null,
        };
        if (lines.some((line) => Number.isNaN(line.pause))) throw new Error(`${id}: odd pause`);
        if (options.size || once === !!lines.length)
            throw new Error(`${id}: ${[...options.keys()].join(', ') || 'no lines'}`);
        if (!once) return [script];
        return rest.filter(Boolean).map((line, n) => ({
            ...script,
            id: `${id}-${n + 1}`,
            lines: line.split(' / ').map((part) => parseLine(part, 0, id)),
        }));
    });
}

/** What one chat has said so far, so that words come back as late as possible. */
export class Memory {
    readonly #queues = new Map<string, readonly unknown[]>();

    /** On top of another one, a conversation can be tried and dropped. */
    constructor(private readonly base?: Memory) {}

    #get(key: string): readonly unknown[] | undefined {
        return this.#queues.get(key) ?? (this.base ? this.base.#get(key) : undefined);
    }

    next(key: string, refill: (first: boolean) => readonly unknown[]): unknown {
        const known = this.#get(key);
        const queue = known?.length ? known : refill(!known);
        this.#queues.set(key, queue.slice(1));
        return queue[0];
    }

    /** Takes over what `other`, which was on top of this one, has used. */
    keep(other: Memory): void {
        for (const [key, queue] of other.#queues) this.#queues.set(key, queue);
    }
}

export interface Voices {
    speaker: Gender;
    listener: Gender;
}

/** Month from 1, minutes since midnight, and days since the first one. */
export interface Now {
    month: number;
    minute: number;
    number: number;
}

/** Fills in one run of a script. Words are fixed for the whole run. */
export class Filler {
    readonly #words = new Map<string, unknown>();
    /** Of the `{=a|b}`. */
    #place: number | undefined;

    constructor(
        private readonly script: string,
        private readonly random: Random,
        private readonly memory: Memory,
        private readonly now: Now,
    ) {}

    fill(text: string, voices: Voices): string {
        const form = (gender: Gender) => (_: string, inner: string) => {
            const [m, f] = inner.includes('|') ? inner.split('|') : ['', inner];
            return (gender === 'm' ? m : f) ?? '';
        };
        return this.#expand(text)
            .replace(/\[([^\]]*)\]/g, form(voices.speaker))
            .replace(/<([^>]*)>/g, form(voices.listener))
            .replace(/⟦(\d+)=([^⟧]*)⟧/g, '[id$1|$2]')
            .trim();
    }

    /** Chooses from the outside in, so that words of the other choices are not used up. */
    #expand(text: string): string {
        const start = text.indexOf('{');
        if (start < 0) return text;
        const parts: string[] = [];
        let [depth, closed, from, end] = [0, 0, start + 1, start];
        for (; end < text.length; end++) {
            const char = text[end]!;
            // The `|` of `[сам|сама]` is another one.
            if (char === '[' || char === '<') closed++;
            else if (char === ']' || char === '>') closed--;
            else if (char === '{') depth++;
            else if (char === '}' && --depth === 0) break;
            else if (char === '|' && depth === 1 && !closed) {
                parts.push(text.slice(from, end));
                from = end + 1;
            }
        }
        if (depth) throw new Error(`${this.script}: a brace is missing in "${text}"`);
        parts.push(text.slice(from, end));
        const chosen = this.#choose(parts);
        return text.slice(0, start) + this.#expand(chosen) + this.#expand(text.slice(end + 1));
    }

    #choose(parts: string[]): string {
        if (parts[0]!.startsWith('=')) {
            const places = parts.map((_, i) => i);
            this.#place ??= this.#inTurn(this.script, places);
            return parts[this.#place % parts.length]!.replace(/^=/, '');
        }
        if (parts.length === 1) return this.#word(parts[0]!);
        // After all were used once, the short ones come back more often, as people do repeat those.
        const key = parts.join('|');
        return this.memory.next(key, (first) => {
            const again = this.random.shuffle(parts);
            const short = again.filter((part) => part.length <= LONG || /\{\w+\}/.test(part));
            return first || short.length < 2 ? again : [...short, ...again.slice(0, 1)];
        }) as string;
    }

    /** So that the same wording does not come twice in a row. */
    #inTurn<T>(key: string, all: readonly T[]): T {
        return this.memory.next(key, () => this.random.shuffle(all)) as T;
    }

    #word(name: string): string {
        const [slot, form] = name.split(':') as [string, string?];
        // `{at:misha}` mentions somebody. The brackets come last, because they have a meaning here.
        if (slot === 'at') return `⟦${person(form!).id}=${person(form!).first}⟧`;
        if (!this.#words.has(slot)) this.#words.set(slot, this.#draw(slot));
        const word = this.#words.get(slot);
        if (typeof word === 'string') {
            if (form) throw new Error(`${this.script}: "${word}" has no other forms`);
            return word;
        }
        const found = (word as Record<string, string>)[form ?? 'n'];
        if (found === undefined) throw new Error(`${this.script}: no such form as {${name}}`);
        return found;
    }

    #draw(slot: string): unknown {
        const pool = slot.replace(/\d+$/, '');
        const list = WORDS[pool];
        if (!list) {
            const made = draw(pool, this.random, this.now.minute, this.now.number);
            if (made === null) throw new Error(`${this.script}: no words for {${slot}}`);
            return made;
        }
        for (let left = list.length * 2; left > 0; left--) {
            const word = this.#inTurn(pool, list);
            const season = typeof word === 'string' ? /^([\d,-]+)~(.*)$/.exec(word) : null;
            if (!season) return word;
            if (range(season[1]!, 12).has(this.now.month)) return season[2]!;
        }
        throw new Error(`${this.script}: nothing in {${slot}} fits this month`);
    }
}
