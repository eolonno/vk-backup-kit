import type { Plan } from './chats.ts';
import { community, ME, person } from './people.ts';
import { Random } from './random.ts';
import { isScene, type Moment, type Scene } from './scenes/index.ts';
import { iso } from './calendar.ts';
import type { Attached } from './script.ts';
import type { Sent } from './timeline.ts';

/** How a file is made. Equal names give the same file. */
export type Recipe =
    | { make: 'photo' | 'video'; scene: Scene; name: string; moment: Moment }
    | { make: 'voice'; name: string; deep: boolean }
    | { make: 'document'; about: string; name: string };

/** One attachment of a message, as the archive describes it and as the backup has it. */
export interface Item {
    type: string;
    category: string;
    url: string | null;
    urlKind: string;
    /** What is stored, or else why nothing is. */
    recipe: Recipe | null;
    status: string | null;
    detail: string;
    http: number | null;
}

const VIDEOS = 17;
const VOICES = 92;
/** Different documents of each kind. Others are sent again, as a plan that is still valid. */
const DOCUMENTS: Record<string, number> = { pdf: 9, sheet: 4, text: 4, gpx: 5, zip: 1 };
const MOVING = new Set<string>(['sea', 'snow', 'cat', 'city', 'mountain', 'lake', 'fireworks']);

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

type Lost = [status: string | null, detail: string, http: number | null, weight: number];
/** Texts of `src/vkbackup/resolvers`. */
const LOST_PHOTO: Lost[] = [
    ['not_found_or_denied', 'VK API error 200: access to album denied', null, 7],
    ['not_found_or_denied', 'VK API error 30: private profile', null, 4],
    ['not_found_or_denied', 'VK API error 15: access denied', null, 3],
    ['not_found_or_denied', 'VK API error 18: page deleted or blocked', null, 4],
    ['not_found_or_denied', '', 404, 5],
    ['auth_required', 'needs a logged-in session (fetch --session)', null, 3],
    ['retryable', 'VK API error 10: internal error', null, 2],
    [null, '', null, 2],
];
const LOST_VIDEO: Lost[] = [
    ['external', 'youtube:', null, 5],
    ['not_found_or_denied', 'video removed', null, 3],
    ['not_found_or_denied', 'access restricted', null, 2],
    ['excluded', 'over fetch.max_file_mb', null, 2],
];
const LOST_FILE: Lost[] = [
    ['not_found_or_denied', '', 404, 4],
    ['not_found_or_denied', 'document deleted', null, 3],
    ['retryable', 'after 3 attempt(s)', 503, 2],
    ['not_a_file', 'empty response', null, 1],
];

const placeholder = (type: string, category: string): Item => ({
    type,
    category,
    url: null,
    urlKind: 'none',
    recipe: null,
    status: 'placeholder',
    detail: 'the export contains no link',
    http: null,
});

/** Turns what the scripts ask for into files, links and reasons why something is missing. */
export class Attachments {
    readonly #random = new Random('attachments');
    #photo = 457_242_000;
    #voices = 0;
    #documents = new Map<string, number>();
    #external = 0;
    #seen = 0;

    /** `single` is the number of photos that could be a video instead. */
    constructor(private readonly single: number) {}

    items(sent: Sent, plan: Plan, number: number): Item[] {
        const moment = {
            wild: plan.key === 'hike',
            month: Number(iso(sent.ts).slice(5, 7)),
            hour: Number(iso(sent.ts).slice(11, 13)),
        };
        return sent.attached.flatMap((one) => {
            const count = this.#random.int(one.low, one.high);
            return Array.from({ length: count }, (_, i) =>
                this.#item(one, `${plan.key} ${number} ${i}`, i, sent.from, moment, count),
            );
        });
    }

    /** Rare things that the scripts do not mention: forwards, stories and videos of others. */
    extra(sent: Sent, plan: Plan): Item[] {
        const random = this.#random;
        if (plan.kind === 'community' || sent.attached.length || sent.text.length < 12) return [];
        const luck = random.next();
        if (luck < 0.006) {
            const count = random.int(1, 4);
            const type = count > 1 ? `${count} attached messages` : 'Attached message';
            return [placeholder(type, 'forward')];
        }
        if (luck < 0.007) return [placeholder('Story', 'other')];
        if (luck < 0.0077) return [this.#lost('video', 'Video', LOST_VIDEO, sent.from)];
        if (luck < 0.0083) return [placeholder('Gift', 'gift')];
        return [];
    }

    #item(
        one: Attached,
        name: string,
        i: number,
        owner: number,
        moment: Moment,
        count: number,
    ): Item {
        const random = this.#random;
        switch (one.kind) {
            case 'photo': {
                if (!isScene(one.about)) throw new Error(`no scene is called ${one.about}`);
                // A photo that is in several chats has to be there everywhere.
                if (!one.key && random.chance(0.045))
                    return this.#lost('photo', 'Photo', LOST_PHOTO, owner);
                const label = one.key ? `${one.key} ${one.about} ${i}` : name;
                if (!one.key && count === 1 && MOVING.has(one.about)) {
                    const every = Math.max(1, Math.floor(this.single / VIDEOS));
                    if (this.#seen++ % every === 2)
                        return this.#video(one.about, label, owner, moment);
                }
                return {
                    ...placeholder('Photo', 'photo'),
                    // `?size=` is added when the picture is there.
                    url: `https://example.com/photo/${random.token(16)}.jpg`,
                    urlKind: 'direct',
                    recipe: { make: 'photo', scene: one.about, name: label, moment },
                    status: 'verified',
                    detail: '',
                    http: 200,
                };
            }
            case 'voice': {
                if (random.chance(0.05))
                    return this.#lost('voice', 'Voice message', LOST_FILE, owner);
                const number = this.#voices++ % VOICES;
                const deep = [person('lyova').id, person('misha').id].includes(owner);
                return this.#direct('Voice message', 'voice', 'mp3', {
                    make: 'voice',
                    name: `${deep ? 'low' : 'high'}-${number}`,
                    deep,
                });
            }
            case 'doc': {
                if (random.chance(0.05)) return this.#lost('doc', 'File', LOST_FILE, owner);
                const about = one.about || 'pdf';
                const number = this.#documents.get(about) ?? 0;
                this.#documents.set(about, number + 1);
                const recipe = {
                    make: 'document',
                    about,
                    name: `${about} ${number % DOCUMENTS[about]!}`,
                } as const;
                return this.#direct('File', 'doc', about, recipe);
            }
            case 'sticker':
                return placeholder('Sticker', 'sticker');
            case 'call':
                return placeholder(random.chance(0.6) ? 'Call' : 'Missed call', 'call');
            case 'poll':
                return placeholder('Poll', 'poll');
            case 'audio':
                return placeholder('Audio file', 'audio');
            case 'wall':
                return {
                    ...placeholder('Wall post', 'wall'),
                    url: `https://vk.com/wall${community('c4').id}_${random.int(100, 9999)}`,
                    urlKind: 'vk_page',
                    status: 'unsupported',
                    detail: 'a VK page without a downloadable file',
                };
            default:
                throw new Error(`no attachment is called ${one.kind}`);
        }
    }

    #direct(type: string, category: string, ext: string, recipe: Recipe): Item {
        return {
            ...placeholder(type, category),
            url: `https://example.com/${category}/${this.#random.token(16)}.${ext}`,
            urlKind: 'direct',
            recipe,
            status: 'verified',
            detail: '',
            http: 200,
        };
    }

    #video(scene: Scene, name: string, owner: number, moment: Moment): Item {
        return {
            ...placeholder('Video', 'video'),
            url: `https://vk.com/video${owner}_${this.#photo++}`,
            urlKind: 'vk_video',
            recipe: { make: 'video', scene, name: name.replaceAll(' ', '-'), moment },
            status: 'verified',
            detail: '',
        };
    }

    #lost(category: string, type: string, reasons: readonly Lost[], owner: number): Item {
        const [status, reason, http] = this.#random.weighted(reasons, (one) => one[3]);
        // YouTube only uses 16 of the 64 signs at the end of an id. `B` to `D` are not among them,
        // so there can be no such video.
        const detail =
            reason === 'youtube:' ? `youtube:DemoOnly_${LETTERS[this.#external++ % 26]}B` : reason;
        const page = `https://vk.com/${category}${owner}_${this.#photo++}`;
        const direct = category === 'voice' || (category === 'doc' && http !== null);
        return {
            type,
            category,
            url: direct ? `https://example.com/${category}/${this.#random.token(16)}` : page,
            urlKind: direct ? 'direct' : `vk_${category}`,
            recipe: null,
            status,
            detail,
            http,
        };
    }
}

export const isOwn = (id: number): boolean => id === ME.id;
export const canMove = (one: Attached): boolean =>
    one.kind === 'photo' && !one.key && one.low === 1 && one.high === 1 && MOVING.has(one.about);
