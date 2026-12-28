import type { Random } from '../random.ts';
import { poster, screen } from './art.ts';
import { cat, food, gift, plant, room } from './home.ts';
import { autumn, camp, forest, lake, mountain, sea, snow } from './nature.ts';
import { Sketch, type Light, type Season } from './sketch.ts';
import { city, fireworks, flowers, garden, night, sunset } from './town.ts';

const SCENES = {
    autumn,
    camp,
    cat,
    city,
    fireworks,
    flowers,
    food,
    forest,
    garden,
    gift,
    lake,
    mountain,
    night,
    plant,
    poster,
    room,
    screen,
    sea,
    snow,
    sunset,
};
export type Scene = keyof typeof SCENES;
export const isScene = (name: string): name is Scene => name in SCENES;

export interface Moment {
    /** 1 to 12 */
    month: number;
    hour: number;
    /** Far from any town, so without houses. */
    wild?: boolean;
}

export const seasonOf = (month: number): Season =>
    (['winter', 'spring', 'summer', 'autumn'] as const)[Math.floor((month % 12) / 3)]!;

function lightOf(scene: Scene, { month, hour }: Moment, random: Random): Light {
    if (scene === 'sunset') return 'sunset';
    const long = [4, 5, 6, 7, 8, 9].includes(month);
    // People also send what they took earlier that day.
    if (hour >= (long ? 22 : 18) || hour < 5) return random.chance(0.7) ? 'night' : 'sunset';
    if (hour >= (long ? 19 : 16)) return random.chance(0.6) ? 'sunset' : 'day';
    if (hour < 9) return random.chance(0.6) ? 'dawn' : 'day';
    return random.chance(long ? 0.15 : 0.4) ? 'grey' : 'day';
}

/** The same `random` gives the same picture, so that a video can move only some of its parts. */
export function draw(
    scene: Scene,
    size: { w: number; h: number },
    random: Random,
    moment: Moment,
    t = 0,
): string {
    const light = lightOf(scene, moment, random);
    const season =
        scene === 'autumn' ? 'autumn' : scene === 'snow' ? 'winter' : seasonOf(moment.month);
    const sketch = new Sketch(size.w, size.h, random, season, light, t, moment.wild);
    SCENES[scene](sketch);
    return sketch.toString();
}
