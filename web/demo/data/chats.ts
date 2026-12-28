import { FIRST_DAY, LAST_DAY } from './calendar.ts';
import { DASHA, TIMUR, TOMAS } from './dialogues/colleagues.ts';
import { FAMILY, MAMA, MISHA } from './dialogues/family.ts';
import { ELIN, GRISHA, IRINA, NASTYA, POLINA, SAVED, SONYA, VADIM } from './dialogues/friends.ts';
import { BOOKS, COURSE, GAMES, GEAR, HIKE, VET, WORK, YARD } from './dialogues/groups.ts';
import { PARTNER_ONCE, RITA_ONCE } from './dialogues/once-close.ts';
import {
    DASHA_ONCE,
    FAMILY_ONCE,
    MAMA_ONCE,
    MISHA_ONCE,
    TIMUR_ONCE,
    TOMAS_ONCE,
    WORK_ONCE,
} from './dialogues/once-family-work.ts';
import {
    COURSE_ONCE,
    ELIN_ONCE,
    GAMES_ONCE,
    GRISHA_ONCE,
    HIKE_ONCE,
    NASTYA_ONCE,
    POLINA_ONCE,
    SONYA_ONCE,
} from './dialogues/once-friends.ts';
import {
    FAMILY_MORE,
    GAMES_MORE,
    HIKE_MORE,
    PARTNER_MORE,
    RITA_MORE,
    WORK_MORE,
} from './dialogues/once-more.ts';
import {
    COURSE_MORE,
    MAMA_MORE,
    SONYA_MORE,
    TOMAS_MORE,
    YARD_ONCE,
} from './dialogues/once-others.ts';
import { PARTNER } from './dialogues/partner.ts';
import { RITA } from './dialogues/rita.ts';
import { community, groupId, ME, person } from './people.ts';

export interface Member {
    key: string;
    from: string;
    to: string;
}

export interface Plan {
    /** Name of the scripts and of the random numbers. */
    key: string;
    id: number;
    kind: 'dm' | 'group' | 'community' | 'self';
    title: string;
    source: string;
    /** About how many messages there are in the end. */
    size: number;
    from: string;
    to: string;
    /** Everyone who can write, with the owner. */
    members: Member[];
    /** Only on days when the office is open. */
    office: boolean;
}

type Options = Partial<Pick<Plan, 'from' | 'to' | 'office'>>;

const defaults = { from: FIRST_DAY, to: LAST_DAY, office: false };
const always = (key: string): Member => ({ key, from: FIRST_DAY, to: LAST_DAY });

const direct = (key: string, source: string, size: number, options: Options = {}): Plan => ({
    ...defaults,
    key,
    id: person(key).id,
    kind: 'dm',
    title: person(key).name,
    source,
    size,
    members: [always('me'), always(key)],
    ...options,
});

/** A member is a name, or a name with dates for who came later or left. */
const group = (
    number: number,
    key: string,
    title: string,
    source: string,
    size: number,
    members: (string | Member)[],
    options: Options = {},
): Plan => ({
    ...defaults,
    key,
    id: groupId(number),
    kind: 'group',
    title,
    source,
    size,
    members: ['me', ...members].map((one) => (typeof one === 'string' ? always(one) : one)),
    ...options,
});

const page = (key: string, source: string, size: number, options: Options = {}): Plan => ({
    ...defaults,
    key,
    id: community(key).id,
    kind: 'community',
    title: community(key).name,
    source,
    size,
    members: [always('me')],
    ...options,
});

export const CHATS: readonly Plan[] = [
    direct('lyova', PARTNER + PARTNER_ONCE + PARTNER_MORE, 4500),
    direct('rita', RITA + RITA_ONCE + RITA_MORE, 3000),
    direct('mama', MAMA + MAMA_ONCE + MAMA_MORE, 820),
    direct('misha', MISHA + MISHA_ONCE, 640),
    direct('dasha', DASHA + DASHA_ONCE, 760, { office: true }),
    direct('timur', TIMUR + TIMUR_ONCE, 380, { office: true }),
    direct('tomas', TOMAS + TOMAS_ONCE + TOMAS_MORE, 520, { office: true }),
    direct('elin', ELIN + ELIN_ONCE, 220, { from: '2025-08-19' }),
    direct('nastya', NASTYA + NASTYA_ONCE, 70),
    direct('grisha', GRISHA + GRISHA_ONCE, 210),
    direct('polina', POLINA + POLINA_ONCE, 170),
    direct('vadim', VADIM, 30, { from: '2025-04-26', to: '2026-06-07' }),
    direct('sonya', SONYA + SONYA_ONCE + SONYA_MORE, 220, { from: '2025-02-20' }),
    direct('irina', IRINA, 60, { from: '2025-05-03' }),
    direct('kostya', '', 0),
    group(11, 'family', 'Берёзкины 🌳', FAMILY + FAMILY_ONCE + FAMILY_MORE, 800, [
        'mama',
        'papa',
        'misha',
    ]),
    group(24, 'hike', 'Горы и озёра', HIKE + HIKE_ONCE + HIKE_MORE, 760, [
        'lyova',
        'polina',
        'marat',
        'ulya',
        { key: 'artyom', from: FIRST_DAY, to: '2025-03-02' },
        { key: 'artyom', from: '2025-04-06', to: LAST_DAY },
    ]),
    group(31, 'games', 'Кубик на ребре', GAMES + GAMES_ONCE + GAMES_MORE, 600, [
        'lyova',
        'grisha',
        'zhenya',
        'ulya',
    ]),
    group(
        52,
        'work',
        'Продукт и тестирование',
        WORK + WORK_ONCE + WORK_MORE,
        1050,
        [
            'alla',
            'dasha',
            'timur',
            'ilya',
            { key: 'oleg', from: FIRST_DAY, to: '2025-12-04' },
            { key: 'karim', from: '2025-09-01', to: LAST_DAY },
        ],
        { office: true },
    ),
    group(
        67,
        'course',
        'Evening English, autumn',
        COURSE + COURSE_ONCE + COURSE_MORE,
        380,
        ['june', 'sonya', 'pavel', 'lena', { key: 'karim', from: '2025-03-14', to: LAST_DAY }],
        { from: '2025-02-19', to: '2026-06-18' },
    ),
    group(
        83,
        'yard',
        'Липовая, 14, подъезд 2',
        YARD + YARD_ONCE,
        170,
        ['zina', 'stepan', 'vera', 'denis'],
        {
            from: '2025-06-16',
        },
    ),
    page('books', BOOKS, 70),
    page('trail', GEAR, 20, { from: '2025-07-02' }),
    page('vet', VET, 30, { from: '2025-04-14' }),
    {
        ...defaults,
        key: 'saved',
        id: ME.id,
        kind: 'self',
        title: 'Saved Messages',
        source: SAVED,
        size: 170,
        members: [always('me')],
    },
];
