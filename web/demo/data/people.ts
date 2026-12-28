/**
 * Everyone in the made-up archive. All names are invented.
 *
 * The app links to `https://vk.com/id<number>` and `/club<number>`. So the numbers have 12 digits:
 * VK has given out some ten digits so far, which means that the links lead to nobody. More digits
 * are not possible, because the app only reads mentions such as `[id900000000002|Name]` with up to
 * 12 of them. They are also safe integers.
 */
const PEOPLE_FROM = 900_000_000_000;
const COMMUNITIES_FROM = 900_100_000_000;
/** Numbers of group chats exist only within one account, so the usual ones lead nowhere either. */
const GROUPS_FROM = 2_000_000_000;

export type Gender = 'm' | 'f';

export interface Person {
    key: string;
    id: number;
    name: string;
    first: string;
    gender: Gender;
    /** Date of the friendship. */
    friend?: string;
    /** Earlier in the list of friends, but not in the newest archive. */
    former?: boolean;
}

type Row = [key: string, name: string, gender: Gender, friend?: string, former?: boolean];

const ROWS: Row[] = [
    ['me', 'Тася Берёзкина', 'f'],
    // With a chat of their own
    ['lyova', 'Лёва Огоньков', 'm', '2022-11-19'],
    ['rita', 'Рита Снегирёва', 'f', '2012-09-03'],
    ['mama', 'Елена Берёзкина', 'f', '2013-05-12'],
    ['misha', 'Миша Берёзкин', 'm', '2020-09-05'],
    ['dasha', 'Даша Клюквина', 'f', '2023-04-17'],
    ['timur', 'Тимур Облаков', 'm', '2023-06-02'],
    ['tomas', 'Tomas Brandel', 'm', '2024-02-08'],
    ['elin', 'Elin Sandvik', 'f', '2025-08-19'],
    ['nastya', 'Настя Ромашкина', 'f', '2015-09-07'],
    ['grisha', 'Гриша Пеночкин', 'm', '2021-03-14'],
    ['polina', 'Полина Ручейкова', 'f', '2024-07-22'],
    ['vadim', 'Вадим Кленовский', 'm'],
    ['sonya', 'Соня Лисичкина', 'f', '2025-02-20'],
    ['irina', 'Ирина Фонарёва', 'f'],
    ['kostya', 'Костя Воробейчик', 'm', '2014-10-30'],
    // Only in groups
    ['papa', 'Андрей Берёзкин', 'm', '2013-05-12'],
    ['zhenya', 'Женя Одуванчиков', 'm', '2021-03-14'],
    ['ulya', 'Уля Кувшинкина', 'f', '2021-04-02'],
    ['artyom', 'Артём Подорожник', 'm', '2022-01-16'],
    ['marat', 'Марат Ясеневый', 'm', '2024-07-22'],
    ['vera', 'Вера Туманова-Лис', 'f', '2025-06-11'],
    ['denis', 'Денис Скворушкин', 'm', '2025-06-12'],
    ['alla', 'Алла Черешнева', 'f', '2023-04-20'],
    ['ilya', 'Илья Перепёлкин', 'm', '2023-05-30'],
    ['oleg', 'Олег Карандашов', 'm', '2023-05-30'],
    ['june', 'June Hollowell', 'f', '2025-02-19'],
    ['pavel', 'Паша Зимородок', 'm', '2025-03-01'],
    ['lena', 'Лена Васильковая', 'f'],
    ['karim', 'Карим Астров', 'm'],
    ['zina', 'Зинаида Лучинина', 'f'],
    ['stepan', 'Степан Калачиков', 'm'],
    // Friends without a chat
    ['f1', 'Алёна Земляничкина', 'f', '2012-10-11'],
    ['f2', 'Борис Щеглов-Рябинин', 'm', '2012-11-02'],
    ['f3', 'Варя Незабудкина', 'f', '2013-01-19'],
    ['f4', 'Глеб Кораблёв-Синицын', 'm', '2013-03-08'],
    ['f5', 'Диана Крыжовникова', 'f', '2013-09-02'],
    ['f6', 'Егор Чижиков-Белый', 'm', '2014-02-14'],
    ['f7', 'Жанна Лепесткова', 'f', '2014-06-28'],
    ['f8', 'Захар Валежников', 'm', '2015-09-05'],
    ['f9', 'Инга Морошкина', 'f', '2015-09-09'],
    ['f10', 'Кирилл Подснежников', 'm', '2015-10-21'],
    ['f11', 'Лада Стрижова-Ким', 'f', '2016-04-03'],
    ['f12', 'Максим Брусникин', 'm', '2016-07-17'],
    ['f13', 'Нина Ласточкина', 'f', '2017-02-26'],
    ['f14', 'Оскар Пружинкин', 'm', '2017-08-13'],
    ['f15', 'Polly Marchbank', 'f', '2018-07-09'],
    ['f16', 'Роман Ежевикин', 'm', '2018-11-24'],
    ['f17', 'Света Кукушкина-Гай', 'f', '2019-05-01'],
    ['f18', 'Степан Дождиков', 'm', '2019-12-31'],
    ['f19', 'Ульяна Малинкина', 'f', '2020-08-08'],
    ['f20', 'Филипп Горошинкин', 'm', '2021-10-10'],
    ['f21', 'Эля Камышова', 'f', '2022-03-27'],
    ['f22', 'Юра Лукошкин', 'm', '2023-09-16'],
    ['f23', 'Mateo Rivelles', 'm', '2025-08-21'],
    ['f24', 'Яна Колокольчикова', 'f', '2026-02-15'],
    ['o1', 'Антон Репейников', 'm', '2013-12-07', true],
    ['o2', 'Кристина Перламутрова', 'f', '2014-04-18', true],
    ['o3', 'Вика Барбарисова', 'f', '2016-09-29', true],
    ['o4', 'DELETED', 'm', '2012-12-21', true],
    ['r1', 'Матвей Тростников', 'm'],
    ['r2', 'Агния Облепихина', 'f'],
    ['r3', 'Виталий Мухоморов', 'm'],
    ['r4', 'Lena Brookfield', 'f'],
    ['r5', 'Семён Ракушкин', 'm'],
    // Followed, without being friends
    ['i1', 'Марфа Светлячкова', 'f'],
    ['i2', 'Joel Fernquist', 'm'],
    ['i3', 'Платон Чернильников', 'm'],
];

export const PEOPLE: readonly Person[] = ROWS.map(([key, name, gender, friend, former], i) => ({
    key,
    id: PEOPLE_FROM + 1001 + i * 37,
    name,
    first: name.split(' ')[0]!,
    gender,
    friend,
    former,
}));

const BY_KEY = new Map(PEOPLE.map((person) => [person.key, person]));

export function person(key: string): Person {
    const found = BY_KEY.get(key);
    if (!found) throw new Error(`nobody is called ${key}`);
    return found;
}

export const ME = person('me');

export interface Community {
    key: string;
    id: number;
    name: string;
    about: string;
}

export const COMMUNITIES: readonly Community[] = [
    ['books', 'Книжный двор', 'Bookshop'],
    ['trail', 'Прокат снаряжения «Тропа»', 'Outdoor gear'],
    ['vet', 'Ветклиника «Усы и хвост»', 'Veterinary clinic'],
    ['c1', 'Рецепты на каждый вечер', 'Food'],
    ['c2', 'Верхнеозёрск: афиша', 'Events'],
    ['c3', 'Настольный угол', 'Board games'],
    ['c4', 'Горы рядом', 'Hiking'],
    ['c5', 'Коты в коробках', 'Animals'],
    ['c6', 'English for Slow Evenings', 'Education'],
    ['c7', 'Плёнка и свет', 'Photography'],
    ['c8', 'Тестировщики пьют чай', 'IT'],
    ['c9', 'Комнатные джунгли', 'Plants'],
    ['c10', 'Вяжем и смотрим сериалы', 'Hobby'],
    ['c11', 'Кинотеатр «Полярная сова»', 'Cinema'],
    ['c12', 'Соседи: Липовая, 14', 'Neighbours'],
    ['c13', 'Велодорожки Верхнеозёрска', 'Cycling'],
    ['c14', 'Lo-fi на кухне', 'Music'],
    ['c15', 'Старые открытки', 'History'],
    ['c16', 'Группа «Тёплый провод»', 'Music'],
].map(([key, name, about], i) => ({
    key: key!,
    id: -(COMMUNITIES_FROM + 101 + i * 13),
    name: name!,
    about: about!,
}));

export function community(key: string): Community {
    const found = COMMUNITIES.find((one) => one.key === key);
    if (!found) throw new Error(`no community is called ${key}`);
    return found;
}

export const groupId = (number: number): number => GROUPS_FROM + number;

export const pageOf = (id: number): string =>
    `https://vk.com/${id < 0 ? 'club' : 'id'}${Math.abs(id)}`;
