import { dayOf, daysBetween, FIRST_DAY, isAway, isHoliday } from './calendar.ts';
import { month, startOf, weekday } from './calendar.ts';
import type { Plan } from './chats.ts';
import { person, type Gender } from './people.ts';
import { Random } from './random.ts';
import { Filler, LONG, Memory, parseScripts, split } from './script.ts';
import type { Attached, Line, Script } from './script.ts';

export interface Sent {
    from: number;
    name: string;
    ts: number;
    text: string;
    attached: Attached[];
}

/** So many conversations are tried, and the one that repeats the least is taken. */
const TRIES = 40;
/** A longer sentence can come back after so many days. */
const FORGOTTEN = 150;
const DAY = 86_400;

const speakerOf = (key: string, plan: Plan): { id: number; name: string; gender: Gender } =>
    plan.kind === 'community' && key === plan.key
        ? { id: plan.id, name: plan.title, gender: 'f' }
        : person(key);

const fits = ({ weekdays, months, from, to }: Script, day: string): boolean =>
    (weekdays?.has(weekday(day)) ?? true) &&
    (months?.has(month(day)) ?? true) &&
    from <= day &&
    day <= to;

/** Which person each speaker of a script is, or null if somebody is not in the chat that day. */
function cast(script: Script, plan: Plan, day: string, random: Random): Map<string, string> | null {
    if (plan.kind === 'self') return new Map([['+', 'me']]);
    if (plan.kind !== 'group')
        return new Map([
            ['+', 'me'],
            ['-', plan.key],
        ]);
    const present = plan.members
        .filter(({ from, to }) => from <= day && day <= to)
        .map(({ key }) => key)
        .filter((key) => key !== 'me' || !plan.office || !isAway(day));
    const names = [...new Set(script.lines.map(({ who }) => who))];
    // Those with a fixed name first, so that nobody else gets their lines.
    const freedom = (who: string) => (/^\d$/.test(who) ? 9 : who.split('|').length);
    const roles = new Map<string, string>();
    for (const who of names.sort((a, b) => freedom(a) - freedom(b))) {
        const taken = new Set(roles.values());
        const choice = who.split('|').flatMap((one) => (/^\d$/.test(one) ? present : [one]));
        const free = choice.filter((one) => present.includes(one) && !taken.has(one));
        if (!free.length) return null;
        roles.set(who, random.pick(free));
    }
    return roles;
}

/** `~left`, `~joined`, `~joined:karim` and `~title:New title`. The app knows them by the name. */
const NOTICES: Record<string, (about: string) => string> = {
    left: () => '[вышел|вышла] из беседы',
    joined: (key) =>
        key ? `пригласил[а] в беседу: ${person(key).name}` : '[вернулся|вернулась] в беседу',
    title: (title) => `изменил[а] название беседы на «${title}»`,
};

/** Seconds until the next message. */
function gap(line: Line, same: boolean, length: number, random: Random): number {
    const typing = 4 + length * random.between(0.15, 0.35);
    if (line.pause) return Math.round(line.pause * 60 * random.between(0.7, 1.4) + typing);
    const wait = same ? random.between(3, 25) : 14 * random.spread(1.1);
    const away = !same && random.chance(0.09) ? random.between(120, 900) : 0;
    return Math.max(2, Math.round(typing + wait + away));
}

interface Played {
    script: Script;
    sent: Sent[];
    draft: Memory;
}

class Chat {
    readonly #random: Random;
    readonly #memory = new Memory();
    /** When something is going on, so that conversations do not overlap. */
    readonly #busy: [number, number][] = [];
    readonly #uses = new Map<Script, { count: number; day: number }>();
    readonly #said = new Map<string, number>();
    /** Script and day: nobody has the same small talk twice a day. */
    readonly #played = new Set<string>();
    /** Small talk does not fit to birthdays, the move and so on. */
    readonly #special = new Set<string>();
    readonly messages: Sent[] = [];

    constructor(private readonly plan: Plan) {
        this.#random = new Random(`chat ${plan.key}`);
    }

    build(): Sent[] {
        const scripts = parseScripts(this.plan.key, this.plan.source);
        for (const script of scripts.filter(({ on }) => on)) {
            const start = startOf(script.on!) + script.at! * 60 + 17;
            const played = this.#play(script, script.on!, start);
            if (!played) throw new Error(`${script.id}: somebody is not in the chat`);
            this.#add(played);
            this.#special.add(script.on!);
        }
        for (const block of Map.groupBy(
            scripts.filter(({ once }) => once),
            ({ once }) => once,
        ).values())
            this.#spread(block);
        this.#fillUp(scripts.filter(({ on, once }) => !on && !once));
        return this.messages.sort((a, b) => a.ts - b.ts);
    }

    /** Over the whole time in this order, because some go on from an earlier one. */
    #spread(block: Script[]): void {
        const { from, to } = this.plan;
        const days = daysBetween(from, to).filter(
            (day) => fits(block[0]!, day) && !isAway(day) && day > from,
        );
        const share = days.length / block.length;
        for (const [i, script] of block.entries())
            for (let left = 30; left > 0; left--) {
                const place = Math.floor((i + this.#random.between(0.1, 0.9)) * share);
                const day = days[place]!;
                if (this.#special.has(day) || (this.plan.office && isHoliday(day))) continue;
                const played = this.#play(script, day, this.#hour(script, day));
                if (!played?.sent.length || !this.#isFree(played.sent)) continue;
                this.#add(played);
                break;
            }
    }

    #hour({ hours: [from, to] }: Script, day: string): number {
        // People get up later when there is no work.
        const early = from + (isHoliday(day) && from < 10 ? 1.5 : 0);
        const hour = this.#random.between(early, Math.max(early, to) + 0.8);
        return startOf(day) + Math.round(hour * 3600);
    }

    #play(script: Script, day: string, start: number): Played | null {
        const roles = cast(script, this.plan, day, this.#random);
        if (!roles) return null;
        const draft = new Memory(this.#memory);
        const minute = Math.floor((start - startOf(day)) / 60);
        const number = Math.round((startOf(day) - startOf(FIRST_DAY)) / DAY);
        const now = { month: month(day), minute, number };
        const filler = new Filler(script.id, this.#random, draft, now);
        const sent: Sent[] = [];
        let ts = start;
        for (const line of script.lines) {
            const speaker = speakerOf(roles.get(line.who)!, this.plan);
            const other = roles.get(line.who === '+' ? '-' : '+');
            const listener = other ? speakerOf(other, this.plan).gender : 'm';
            const notice = /^~(\w+)(?::(.*))?$/.exec(line.text);
            const source = notice
                ? `${speaker.name} ${NOTICES[notice[1]!]!(notice[2] ?? '')}`
                : line.text;
            const voices = { speaker: speaker.gender, listener };
            const { text, attached } = split(filler.fill(source, voices));
            if (!text && !attached.length) continue;
            const before = sent.at(-1);
            if (before) ts += gap(line, before.from === speaker.id, text.length, this.#random);
            sent.push({ from: speaker.id, name: speaker.name, ts, text, attached });
        }
        this.#shorten(script, sent);
        return { script, sent, draft };
    }

    /** Lets a conversation end where it would only repeat what was said not long ago. */
    #shorten(script: Script, sent: Sent[]): void {
        while (!script.on && sent.length > 2 && this.#isStale(sent.at(-1)!)) sent.pop();
    }

    #isStale({ text, ts, attached }: Sent): boolean {
        const last = attached.length ? undefined : this.#said.get(text);
        const pause = text.length > LONG ? FORGOTTEN : text.length > 5 ? FORGOTTEN / 3 : 0;
        return last !== undefined && Math.abs(ts - last) < pause * DAY;
    }

    #add({ script, sent, draft }: Played): void {
        this.#memory.keep(draft);
        this.#played.add(`${script.id} ${dayOf(sent[0]!.ts)}`);
        this.messages.push(...sent);
        this.#busy.push([sent[0]!.ts, sent.at(-1)!.ts]);
        for (const { text, ts } of sent) this.#said.set(text, ts);
        const count = (this.#uses.get(script)?.count ?? 0) + 1;
        this.#uses.set(script, { count, day: Math.floor(sent[0]!.ts / DAY) });
    }

    #isFree(sent: readonly Sent[]): boolean {
        const [start, end] = [sent[0]!.ts, sent.at(-1)!.ts];
        return (
            dayOf(end) <= this.plan.to &&
            this.#busy.every(([from, to]) => end + 600 < from || start > to + 600)
        );
    }

    /** How much of it was said before. The longer ago, the less it matters. */
    #cost(sent: readonly Sent[]): number {
        let cost = 0;
        for (const { text, ts } of sent) {
            const last = text.length > LONG ? this.#said.get(text) : undefined;
            if (last !== undefined) cost += 1 + 60 / (1 + Math.abs(ts - last) / DAY);
        }
        return cost / sent.length;
    }

    /** Conversations of every day, until the chat is about as long as planned. */
    #fillUp(scripts: Script[]): void {
        if (!scripts.length) return;
        const weights = scripts.reduce((sum, { weight }) => sum + weight, 0);
        const lines = scripts.reduce((sum, one) => sum + one.lines.length * one.weight, 0);
        // Some days have no room or nothing that fits, so it takes a few rounds.
        for (let round = 0; round < 6; round++) {
            const sessions = Math.round(
                (this.plan.size - this.messages.length) / (lines / weights),
            );
            if (sessions > 0) this.#round(scripts, sessions);
        }
    }

    #round(scripts: Script[], sessions: number): void {
        for (const day of pickDays(this.plan, sessions, this.#random)) {
            if (this.#special.has(day)) continue;
            const possible = scripts.filter(
                (script) =>
                    fits(script, day) &&
                    !this.#played.has(`${script.id} ${day}`) &&
                    (this.#uses.get(script)?.count ?? 0) < script.max,
            );
            const best = possible.length ? this.#best(possible, day) : null;
            if (best) this.#add(best);
        }
    }

    #best(scripts: Script[], day: string): Played | null {
        const number = Math.floor(startOf(day) / DAY);
        let best: (Played & { cost: number }) | null = null;
        for (let i = 0; i < TRIES && best?.cost !== 0; i++) {
            const script = this.#random.weighted(scripts, (one) => {
                const last = this.#uses.get(one);
                const rest = last ? Math.min(1, Math.abs(number - last.day) / 20) ** 2 : 1;
                return one.weight * rest + 0.001;
            });
            const played = this.#play(script, day, this.#hour(script, day));
            if (!played?.sent.length || !this.#isFree(played.sent)) continue;
            const cost = this.#cost(played.sent);
            if (!best || cost < best.cost) best = { ...played, cost };
        }
        return best;
    }
}

export const buildChat = (plan: Plan): Sent[] => new Chat(plan).build();

/** Days of the conversations, in order: busy ones several times, and quiet weeks with none. */
function pickDays(plan: Plan, sessions: number, random: Random): string[] {
    const weights = new Map<string, number>();
    let week = 1;
    for (const day of daysBetween(plan.from, plan.to)) {
        if (weekday(day) === 1) week = random.chance(0.1) ? 0.12 : random.spread(0.35);
        let weight = week * random.spread(0.6);
        if (plan.office && isHoliday(day)) weight = 0;
        else if (!plan.office && weekday(day) > 5) weight *= 1.25;
        if (isAway(day)) weight *= plan.kind === 'group' ? 0.4 : 0.04;
        // The first conversation of a chat that begins later is written by hand.
        if (day === plan.from && plan.from > FIRST_DAY) weight = 0;
        weights.set(day, weight);
    }
    const days = [...weights.keys()];
    return Array.from({ length: Math.max(0, sessions) }, () =>
        random.weighted(days, (day) => weights.get(day)!),
    ).sort();
}
