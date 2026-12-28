import { iso, startOf, written } from './calendar.ts';
import { COMMUNITIES, community, ME, pageOf, PEOPLE, person } from './people.ts';
import { Random } from './random.ts';
import type { Scene } from './scenes/index.ts';

/** One line of a page next to the chats, as `Entry` in `src/vkbackup/sections.py`. */
export interface Entry {
    section: string;
    current: boolean;
    group: string;
    album: string;
    person: number | null;
    title: string;
    text: string;
    url: string;
    ts: number | null;
    extra: string;
    attachments: [title: string, url: string][];
    hidden: boolean;
    /** What the stored picture shows, and a name for its random numbers. */
    picture: { scene: Scene; name: string } | null;
    /** A picture that VK no longer has. */
    lost: boolean;
}

const entry = (section: string, more: Partial<Entry>): Entry => ({
    section,
    current: true,
    group: '',
    album: '',
    person: null,
    title: '',
    text: '',
    url: '',
    ts: null,
    extra: '',
    attachments: [],
    hidden: false,
    picture: null,
    lost: false,
    ...more,
});

const at = (day: string, time = '12:00'): number => {
    const [hour, minute] = time.split(':').map(Number);
    return startOf(day) + hour! * 3600 + minute! * 60;
};

/** Objects of people and communities who do not exist, so that these pages do not exist either. */
const objectOf = (kind: string, owner: number, number: number) =>
    `https://vk.com/${kind}${owner}_${number}`;

const PROFILE: [label: string, value: string][] = [
    ['Full name', ME.name],
    ['Registration date', '25 Aug 2012 at 6:14 pm'],
    ['Birthday', '3 October 1996'],
    ['Gender', 'Female'],
    ['Relationship', `Engaged to ${person('lyova').name}`],
    ['City', 'Верхнеозёрск'],
    ['Hometown', 'Малые Ключи'],
    ['Languages', 'Русский, English'],
    ['Siblings', person('misha').name],
    ['Company', 'Липа Софт, тестирование'],
    ['University', 'Верхнеозёрский технический университет, 2018'],
    ['School', 'Школа № 7, 2013'],
    ['Status message', 'а если нажать дважды?'],
    ['Interests', 'горы, настольные игры, комнатные растения, хлеб'],
    ['Favorite music', 'Тёплый провод, Paper Harbour, Mint Observatory'],
    ['Favorite movies', 'Ночь на маяке, Последний трамвай'],
    ['Favorite books', 'Птичий переулок, Письма из депо'],
    ['Favorite games', 'Караваны Севера, Маяки'],
    ['About me', 'Ломаю программы, чтобы их починили.\nЖиву с кошкой Гречкой и звукорежиссёром.'],
];

const GIFTS: [from: string | null, day: string, text: string][] = [
    ['lyova', '2026-10-03', 'Самой смелой, самой смешной, самой моей ❤️'],
    ['rita', '2026-10-03', 'Тридцать! Барсук передаёт поклон'],
    ['mama', '2026-10-03', 'Доченька, с днём рождения! Папа тоже нажимал кнопку'],
    ['elin', '2026-10-03', 'Happy birthday from the north! The candles are lit'],
    ['dasha', '2026-09-14', 'Поздравляю с помолвкой! Барон Пушок гавкает от радости'],
    ['nastya', '2026-09-20', 'Счастья вам двоим!'],
    ['misha', '2026-03-08', 'Лучшей сестре. Это не носки'],
    ['lyova', '2026-02-14', 'Сторона А и сторона Б'],
    ['rita', '2025-12-31', 'Пусть заказчики знают, чего хотят'],
    ['lyova', '2025-10-03', 'С днём рождения, Тася!'],
    ['rita', '2025-10-03', 'Я первая!'],
    ['mama', '2025-10-03', 'Будь здорова, моя радость'],
    ['sonya', '2025-10-03', 'Happy birthday, dear classmate!'],
    ['grisha', '2025-10-03', 'Плюс десять победных очков'],
    ['tomas', '2025-10-03', ''],
    ['misha', '2025-03-08', 'С праздником, начальник'],
    ['nastya', '2024-10-03', 'С днём рождения! Не пропадай'],
    ['kostya', '2023-10-03', 'Не грусти, намажь мёдом'],
    ['rita', '2021-10-03', 'Четверть века! Ты антиквариат'],
    ['f1', '2019-10-03', ''],
    ['rita', '2016-10-03', 'Двадцать лет, а почерк прежний'],
    ['f12', '2016-12-31', 'С Новым годом!'],
    [null, '2014-10-03', ''],
    ['f2', '2013-12-31', 'С наступающим!'],
];

interface Album {
    id: string;
    title: string;
    photos: [scene: Scene, day: string, title: string, text?: string][];
}
const ALBUMS: Album[] = [
    {
        id: '-6',
        title: 'Profile pictures',
        photos: [
            ['mountain', '2026-08-02', ''],
            ['cat', '2025-05-11', 'Главная в доме'],
            ['autumn', '2023-10-08', ''],
            ['sea', '2021-07-19', ''],
            ['flowers', '2018-05-27', ''],
            ['city', '2015-09-01', ''],
        ],
    },
    {
        id: '281000014',
        title: 'Горы, июль 2025',
        photos: [
            ['mountain', '2025-07-12', 'Первый день, рюкзаки ещё тяжёлые'],
            ['forest', '2025-07-13', 'Тропа вдоль ручья'],
            ['mountain', '2025-07-14', 'Перевал'],
            ['mountain', '2025-07-15', 'Утро над туманом'],
            ['lake', '2025-07-16', 'Вода ледяная, проверили все'],
            ['night', '2025-07-16', 'Столько звёзд я не видела никогда'],
            ['mountain', '2025-07-17', ''],
            ['forest', '2025-07-18', 'Здесь Марат потерял шапку'],
            ['sunset', '2025-07-19', 'Последний вечер'],
            [
                'mountain',
                '2025-07-20',
                'Сто четыре километра',
                'Девять дней, один дождь, ноль ссор.\nСпасибо, ребята!',
            ],
        ],
    },
    {
        id: '274000009',
        title: 'Море',
        photos: [
            ['sea', '2025-08-17', 'Доехали!'],
            ['sea', '2025-08-18', ''],
            ['sunset', '2025-08-19', 'Вечер, когда мы познакомились с Elin и Mateo'],
            ['sea', '2025-08-21', 'Лодка со сломанным зонтом'],
            ['food', '2025-08-22', 'Завтрак на веранде'],
            ['sea', '2025-08-23', 'До свидания, море'],
        ],
    },
    {
        id: '283000021',
        title: 'Гречка',
        photos: [
            ['cat', '2025-04-12', 'Первый вечер дома'],
            ['cat', '2025-04-20', 'Освоила подоконник'],
            ['cat', '2025-06-16', 'Новая квартира одобрена'],
            ['cat', '2025-09-05', ''],
            ['cat', '2025-12-24', 'Ждёт, когда уйдут гости'],
            ['cat', '2026-04-12', 'Год вместе!'],
            ['cat', '2026-08-30', ''],
        ],
    },
    {
        id: '251000003',
        title: 'Дача и огород',
        photos: [
            ['garden', '2019-06-15', 'Папины грядки'],
            ['flowers', '2019-06-16', ''],
            ['garden', '2021-08-07', 'Помидоры захватили теплицу'],
            ['lake', '2022-07-23', 'Наш пруд'],
            ['garden', '2024-05-10', 'Восемь рядов картошки'],
            ['garden', '2026-06-20', 'Всё взошло, папа счастлив'],
        ],
    },
    {
        id: '249000002',
        title: 'Город',
        photos: [
            ['city', '2019-03-02', ''],
            ['snow', '2020-01-05', 'Самая снежная зима'],
            ['city', '2022-09-17', 'Мост, по которому я хожу на работу'],
            ['autumn', '2024-10-13', 'Парк за углом'],
            ['fireworks', '2026-01-01', 'С Новым годом!'],
            ['city', '2026-05-30', ''],
        ],
    },
];

const PHOTO_COMMENTS: [from: string, day: string, text: string][] = [
    ['rita', '2026-08-02', 'Беру этот вид себе в мастерскую!'],
    ['mama', '2026-08-02', 'Красота какая! А шапка с тобой была?'],
    ['polina', '2025-07-21', 'Лучший кадр похода'],
    ['marat', '2025-07-21', 'Шапку прошу считать памятником'],
    ['ulya', '2025-07-22', 'Хочу обратно!!'],
    ['elin', '2025-08-24', 'The umbrella deserves its own album'],
    ['f23', '2025-08-25', 'I can still taste those pancakes'],
    ['lyova', '2025-04-12', 'Наша девочка'],
    ['misha', '2025-04-13', 'Дядя Миша уже в пути'],
    ['dasha', '2025-04-14', 'Умираю от этих глаз'],
    ['nastya', '2024-05-11', 'Восемь рядов, это серьёзно'],
    ['papa', '2024-05-11', 'Девять. Один за сараем'],
    ['kostya', '2022-07-24', 'Помню этот пруд, там жила лягушка-басист'],
    ['f12', '2020-01-06', 'Вот это зима была'],
    ['f5', '2018-05-28', 'Весна тебе к лицу'],
    ['rita', '2015-09-01', 'Первый курс, держись!'],
];

const VIDEOS: [title: string, day: string, about: string][] = [
    ['Гречка против пылесоса', '2025-05-02', ''],
    ['Перевал, ветер, Марат поёт', '2025-07-14', 'Звук лучше убавить'],
    ['Как мы несли диван', '2025-06-14', 'Гриша комментирует'],
    ['Первый снег на Липовой', '2025-11-16', ''],
    ['Папа и аккордеон', '2026-06-25', 'Мишин диплом'],
    ['Семь озёр за семь минут', '2026-07-29', 'Смонтировал Артём'],
    ['Выпускной, песня под гитару', '2013-06-22', ''],
];

const WALL: [day: string, text: string, attached?: string][] = [
    ['2026-09-13', 'Он спросил, я сказала «да», кошка воздержалась.', 'Photo'],
    ['2026-07-29', 'Семь озёр, один мокрый Артём и лучшая каша на свете.', 'Video'],
    ['2026-01-01', 'Спасибо, 2025-й. Ты был с картонными коробками, горами и шерстью на свитере.'],
    [
        '2025-11-03',
        'Впервые рассказывала со сцены, как ломаю чужие программы. Не упала, люди смеялись в нужных местах.',
        'Photo',
    ],
    ['2025-07-21', 'Вернулись. Сто четыре километра, один дождь, ноль ссор.', 'Album'],
    ['2025-06-15', 'Новый адрес, старые кружки.'],
    ['2025-04-13', 'Знакомьтесь, это Гречка. Она тут теперь главная.', 'Photo'],
    ['2023-05-02', 'Неделя на новой работе. Меня хвалят за то, что всё сломалось!'],
    ['2018-06-29', 'Диплом. Спать.'],
    ['2014-02-23', 'Кто идёт на каток?'],
    ['2013-06-23', 'Прощай, школа! Рита, верни ластик.'],
];

const COMMENTS: [day: string, text: string, where: 'wall' | 'photo' | 'video', current?: false][] =
    [
        ['2026-10-18', 'А можно рецепт в граммах, а не «на глаз»?', 'wall'],
        [
            '2026-08-05',
            'Мы были там неделю назад, тропа сухая, у третьего озера бревно вместо моста.',
            'wall',
        ],
        ['2026-04-02', 'Рита, это лучшая сова в мире', 'photo'],
        ['2026-02-11', 'Подскажите, а запись лекции будет?', 'wall'],
        [
            '2025-11-30',
            'Играли вчера вчетвером, правила на странице 12 противоречат странице 4',
            'wall',
        ],
        ['2025-09-14', 'Какая прелесть! У нас такая же, только серая и вредная', 'photo'],
        ['2025-08-28', 'It was so good to meet you both!', 'photo'],
        ['2025-06-02', 'Отдам коробки после переезда, много, самовывоз', 'wall'],
        ['2025-03-19', 'Досмотрела до конца, спасибо за перевод!', 'video'],
        ['2024-12-22', 'Лёва, на 2:14 слышно, как ты уронил ложку', 'video'],
        ['2023-10-09', 'Спасибо за поздравления, вы чудесные!', 'wall'],
        ['2021-07-21', 'Вода была холоднее, чем кажется', 'photo'],
        ['2019-06-16', 'Это не сорняк, это мята!', 'photo'],
        ['2017-04-08', 'Продано, спасибо', 'wall', false],
        ['2015-01-12', 'первый', 'wall', false],
    ];

const BOOKMARKS: [group: string, title: string][] = [
    ['link', 'Карта троп вокруг Верхнеозёрска'],
    ['link', 'Как пересадить монстеру и не поссориться'],
    ['link', 'Таблица неправильных глаголов'],
    ['link', 'Калькулятор: сколько краски на одну стену'],
    ['link', 'Веранда у реки, аренда'],
    ['article', 'Почему скрипит паркет'],
    ['article', 'Хлеб без замеса: первая удачная буханка'],
    ['article', 'Как рассказать о баге так, чтобы его починили'],
    ['article', 'Двадцать маршрутов на один день'],
    ['post', 'Афиша кукольного театра на ноябрь'],
    ['post', 'Список настольных игр на двоих'],
    ['post', 'Осенний набор на курсы керамики'],
    ['video', 'Как завязать пять походных узлов'],
    ['video', 'Кошка и робот-пылесос, полная версия'],
    ['product', 'Термос, 1 л, зелёный'],
    ['product', 'Лампа с жёлтым абажуром'],
];

const MUSIC: [id: string, album: string, songs: string[]][] = [
    [
        '0',
        'My music',
        [
            'Тёплый провод - Фонари',
            'Paper Harbour - Low Tide Radio',
            'Подъезд 4 - Окна',
            'Mint Observatory - Slow Trains',
            'Сёстры Метель - Чайник',
            'The Quiet Lifts - Eleven Floors',
            'Кот и Компот - Июль',
            'Odd Lanterns - Second Snow',
            'Северный двор - Последняя электричка',
            'Velvet Umbrella - Postcards',
            'Бумажный слон - Мосты',
            'Harbour Lights Club - Moths',
            'Дождь по средам - Плащ',
            'Tin Garden - Morning Bus',
            'Тёплый провод - Соседи сверху',
            'Paper Harbour - Salt on the Windows',
            'Подъезд 4 - Почтовый ящик',
            'Чайник Шрёдингера - Завтра зачёт (demo)',
        ],
    ],
    [
        '71',
        'В дорогу',
        [
            'Slow Compass - Northbound',
            'Рюкзак и Ветер - Третий перевал',
            'Miles of Wool - Campfire Maths',
            'Белая Палатка - Утро',
            'The Borrowed Maps - Left at the River',
            'Рюкзак и Ветер - Сухие носки',
            'Lantern Season - Seven Lakes',
        ],
    ],
    [
        '72',
        'Для работы',
        [
            'Desk Weather - Grey Keys',
            'Loop Kitchen - Kettle in C',
            'Desk Weather - Soft Deadline',
            'Тихий Офис - Вентиляция',
            'Loop Kitchen - Rain, Slightly Late',
        ],
    ],
];

/** Later photos have higher numbers. */
const photoNumber = (ts: number): number => 457_200_000 + Math.floor((ts - 1_300_000_000) / 4000);

/** The newest photo that somebody could comment on that day. */
function photoBefore(day: string): number {
    const taken = ALBUMS.flatMap(({ photos }) => photos.map(([, date], i) => ({ date, i })))
        .filter(({ date }) => date <= day)
        .sort((a, b) => a.date.localeCompare(b.date))
        .at(-1);
    return taken ? photoNumber(at(taken.date)) + taken.i : photoNumber(at(day));
}

function people(): Entry[] {
    const random = new Random('friends');
    const lines = PEOPLE.filter(({ friend }) => friend)
        .toSorted((a, b) => b.friend!.localeCompare(a.friend!))
        .map((one) =>
            entry('friends', {
                // A deleted account keeps its number, but not its name.
                current: !one.former,
                person: one.id,
                title: one.name,
                url: pageOf(one.id),
                ts: at(one.friend!, `${random.int(9, 22)}:${random.int(0, 59)}`),
            }),
        );
    const asked = PEOPLE.filter(({ key }) => /^r\d$/.test(key)).map((one, i) =>
        entry('requests', {
            person: one.id,
            title: one.name,
            url: pageOf(one.id),
            ts: at(['2026-11-02', '2026-08-20', '2025-12-11', '2025-08-30', '2023-02-17'][i]!),
        }),
    );
    const followed = PEOPLE.filter(({ key }) => /^i\d$/.test(key)).map((one, i) =>
        entry('idols', {
            person: one.id,
            title: one.name,
            url: pageOf(one.id),
            ts: at(['2026-04-11', '2025-03-05', '2022-01-29'][i]!),
            current: i < 2,
        }),
    );
    const followedPages = COMMUNITIES.map((one, i) =>
        entry('subscriptions', {
            person: one.id,
            title: one.name,
            url: pageOf(one.id),
            extra: one.about,
            current: i !== 17,
        }),
    );
    return [...lines, ...asked, ...followed, ...followedPages];
}

function likes(): Entry[] {
    const random = new Random('likes');
    const kinds: [group: string, page: string, count: number][] = [
        ['photo', 'photo', 96],
        ['post', 'wall', 71],
        ['video', 'video', 24],
        ['comment', 'wall', 18],
        ['clip', 'clip', 9],
    ];
    return kinds.flatMap(([group, page, count]) =>
        Array.from({ length: count }, () => {
            const owner =
                page === 'photo' && random.chance(0.7)
                    ? random.pick(PEOPLE).id
                    : random.pick(COMMUNITIES).id;
            return entry('likes', {
                group,
                url: objectOf(page, owner, random.int(100, 99_999)),
                current: !random.chance(0.03),
            });
        }),
    );
}

export function buildEntries(): Entry[] {
    const random = new Random('entries');
    const profile = [
        ...PROFILE.map(([title, text]) => entry('profile', { title, text })),
        ...['Mobile', 'Email', 'Linked device', ''].map((title) =>
            entry('profile', { title, hidden: true }),
        ),
    ];
    const names = [
        entry('names', {
            text: 'Таисия Берёзкина to Тася Берёзкина',
            ts: at('2015-09-02', '19:20'),
        }),
        entry('names', { text: 'Тася Ёжикова to Таисия Берёзкина', ts: at('2013-04-01', '23:05') }),
    ];
    const gifts = GIFTS.map(([from, day, text], i) =>
        entry('gifts', {
            person: from ? person(from).id : null,
            title: from ? person(from).name : 'DELETED',
            text,
            ts: at(day, `${random.int(8, 22)}:${random.int(10, 59)}`),
            picture: { scene: 'gift', name: `present ${i % 17}` },
            lost: i === 22,
            current: i !== 21,
        }),
    );
    const photos = ALBUMS.flatMap(({ id, title: album, photos }) =>
        photos.map(([scene, day, title, text = ''], i) =>
            entry('photos', {
                group: id,
                album,
                title,
                text,
                url: objectOf('photo', ME.id, photoNumber(at(day)) + i),
                ts: at(day, `${scene === 'night' ? 22 : random.int(9, 18)}:${random.int(10, 59)}`),
                picture: { scene, name: `album ${id} ${i}` },
                lost: id === '249000002' && i === 0,
            }),
        ),
    );
    const removed = entry('photos', {
        group: '249000002',
        album: 'Город',
        title: 'Старый вокзал',
        url: objectOf('photo', ME.id, photoNumber(at('2017-02-11'))),
        ts: at('2017-02-11', '14:10'),
        picture: { scene: 'city', name: 'album removed' },
        current: false,
    });
    const photoComments = PHOTO_COMMENTS.map(([from, day, text]) =>
        entry('photo_comments', {
            group: String(photoBefore(day)),
            person: person(from).id,
            title: person(from).name,
            text,
            ts: at(day, `${random.int(13, 22)}:${random.int(10, 59)}`),
        }),
    );
    const videos = VIDEOS.map(([title, day, extra], i) =>
        entry('videos', {
            group: i < 6 ? '1' : '-2',
            album: i < 6 ? 'Uploaded' : 'Added',
            title,
            extra,
            url: objectOf('video', ME.id, 456_239_017 + i),
            ts: at(day, `${random.int(12, 21)}:${random.int(10, 59)}`),
        }),
    );
    const stories = [
        '2026-11-08',
        '2026-07-22',
        '2026-06-20',
        '2026-02-14',
        '2025-12-31',
        '2025-08-20',
        '2025-07-17',
        '2025-04-12',
        '2024-12-31',
    ].map((day, i) =>
        entry('stories', {
            url: objectOf('story', ME.id, 456_239_101 + i),
            ts: at(day, `${random.int(12, 22)}:${random.int(10, 59)}`),
            current: i !== 8,
        }),
    );
    const wall = WALL.map(([day, text, attached], i) =>
        entry('wall', {
            text,
            url: objectOf('wall', ME.id, 900 - i * 37),
            ts: at(day, `${random.int(12, 22)}:${random.int(10, 59)}`),
            attachments: attached
                ? [[attached, objectOf(attached.toLowerCase(), ME.id, 457_240_000 + i)]]
                : [],
        }),
    );
    const comments = COMMENTS.map(([day, text, where, current = true], i) => {
        const owner =
            where === 'wall' ? random.pick(COMMUNITIES).id : person(i % 2 ? 'rita' : 'f3').id;
        return entry('comments', {
            text,
            url: objectOf(where, owner, 1000 + i * 91),
            ts: at(day, `${random.int(9, 23)}:${random.int(10, 59)}`),
            attachments: i === 1 ? [['Photo', objectOf('photo', ME.id, 457_241_001)]] : [],
            current,
        });
    });
    const bookmarks = BOOKMARKS.map(([group, title], i) =>
        entry('bookmarks', {
            group,
            title,
            url: ['link', 'article'].includes(group)
                ? `https://example.com/${random.token(8)}`
                : objectOf(
                      group === 'post' ? 'wall' : group,
                      community(`c${(i % 16) + 1}`).id,
                      200 + i * 7,
                  ),
            ts: at(`2026-${String(11 - Math.floor(i / 2)).padStart(2, '0')}-1${i % 9}`),
        }),
    );
    const documents = [
        ['Диплом, черновик 7 (последний).docx', '2018-05-30'],
        ['Договор аренды, Липовая 14.pdf', '2025-05-04'],
        ['Список вещей в поход.pdf', '2025-05-28'],
        ['trek-july.gpx', '2025-07-10'],
        ['mountains-2025.zip', '2025-07-21'],
        ['certificate-B2.pdf', '2025-06-24'],
        ['Доклад «А если нажать дважды».pdf', '2025-10-30'],
        ['Гости.xlsx', '2026-09-27'],
    ].map(([title, day], i) =>
        entry('documents', {
            title: title!,
            url: objectOf('doc', ME.id, 660_000_101 + i),
            ts: at(day!, `${random.int(10, 20)}:${random.int(10, 59)}`),
        }),
    );
    const music = MUSIC.flatMap(([group, album, songs]) =>
        songs.map((title) =>
            entry('music', {
                group,
                album,
                title,
                extra: `${random.int(2, 5)}:${random.int(10, 59)}`,
            }),
        ),
    );
    const apps = ['Шахматы по переписке', 'Шагомер друзей', 'Огород на окне', 'Слова по кругу'].map(
        (title, i) =>
            entry('apps', {
                title,
                // Numbers of apps are short. Such a long one was never given out.
                url: `https://vk.com/app${900_200_000_000 + i}`,
                extra: ['Games', 'Health', 'Games', 'Education'][i]!,
                current: i !== 3,
            }),
    );
    return [
        ...[profile, names, people(), gifts, photos, [removed], photoComments, videos, stories],
        ...[wall, comments, likes(), bookmarks, documents, music, apps],
    ].flat();
}

export const dateText = (ts: number | null): string => (ts === null ? '' : written(ts));
export const isoOrNull = (ts: number | null): string | null => (ts === null ? null : iso(ts));

/** The pages of the newest archive. The numbers fit the entries above. */
export function buildCoverage(
    entries: readonly Entry[],
): [name: string, state: string, n: number][] {
    const count = (section: string, group?: string) =>
        entries.filter(
            (one) =>
                one.current &&
                one.section === section &&
                (group === undefined || one.group === group),
        ).length;
    const files = new Map<string, [state: string, entries: number]>();
    const read = (name: string, entries: number) =>
        files.set(name, [entries ? 'read' : 'empty', entries]);
    read('profile/page-info.html', count('profile'));
    read('profile/name-changes.html', count('names'));
    read('profile/friends0.html', count('friends'));
    read('profile/friends-requests0.html', count('requests'));
    read('profile/friends-idols0.html', count('idols'));
    read('profile/subscriptions0.html', count('subscriptions'));
    for (const name of ['gifts', 'stories', 'documents']) read(`profile/${name}.html`, count(name));
    read('comments/comments0.html', count('comments'));
    read('wall/wall0.html', count('wall'));
    read('apps/installed-apps.html', count('apps'));
    const pages: [section: string, name: (group: string) => string][] = [
        ['likes', (group) => `likes/${group}/likes0.html`],
        ['photos', (group) => `photos/photo-albums/${group}.html`],
        ['photo_comments', (group) => `photos/photo-comments/${group}/comments0.html`],
        ['videos', (group) => `video/video-albums/${group}.html`],
        ['music', (group) => `audio/audio-albums/${group}/audios0.html`],
        ['bookmarks', (group) => `bookmarks/${group}/bookmarks0.html`],
    ];
    for (const [section, name] of pages)
        for (const { group } of entries.filter((one) => one.section === section))
            read(name(group), count(section, group));
    read('likes/market/likes0.html', 0);
    read('bookmarks/clip/bookmarks0.html', 0);
    for (const name of [
        'index.html',
        'style.css',
        'messages/index-messages.html',
        'likes/likes.html',
        'bookmarks/bookmarks.html',
        'photos/photo-albums.html',
        'video/video-albums.html',
        'audio/audio-albums.html',
    ])
        files.set(name, ['index', 0]);
    for (const name of [
        'payments/cards-info.html',
        'payments/payments-history.html',
        'payments/votes-history.html',
        'ads/interests.html',
        'ads/geo-points.html',
        'sessions/sessions0.html',
        'verification/verification.html',
        'other/bans.html',
        'other/support.html',
        'other/external-contacts.html',
        'profile/phone-changes.html',
        'profile/email-changes.html',
        'profile/blacklist.html',
    ])
        files.set(name, ['skipped', 0]);
    files.set('profile/mini-apps-badges.html', ['unknown', 3]);
    return [...files].map(([name, [state, n]]) => [name, state, n]);
}
