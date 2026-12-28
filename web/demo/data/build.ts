import { resolve } from 'node:path';
import { Attachments, canMove, isOwn, type Item, type Recipe } from './attachments.ts';
import { iso, written } from './calendar.ts';
import { CHATS } from './chats.ts';
import { buildCoverage, buildEntries, dateText, isoOrNull, type Entry } from './entries.ts';
import { document, gift, parallel, photo, video, voice, withFolder, type File } from './media.ts';
import { ME } from './people.ts';
import { Random } from './random.ts';
import { fetchedBy, RUNS } from './runs.ts';
import { buildChat } from './timeline.ts';
import { sha256, Writer } from './writer.ts';

export interface Summary {
    catalog: string;
    storage: string;
    chats: number;
    messages: number;
    attachments: number;
    entries: number;
    /** Different stored files by extension. */
    files: Record<string, number>;
    bytes: number;
}

function make(recipe: Recipe, folder: string): Promise<File> {
    switch (recipe.make) {
        case 'photo':
            return photo(recipe.scene, recipe.name, recipe.moment);
        case 'video':
            return video(recipe.scene, recipe.name, recipe.moment, folder);
        case 'voice':
            return voice(recipe.name, recipe.deep, folder);
        case 'document':
            return document(recipe.about, recipe.name);
    }
}

function makePicture({ picture, ts }: Entry): Promise<File> {
    const { scene, name } = picture!;
    if (scene === 'gift') return gift(name);
    const [month, hour] = [Number(iso(ts!).slice(5, 7)), Number(iso(ts!).slice(11, 13))];
    return photo(scene, name, { month, hour });
}

/** Everything in the chats, with the numbers that VK gives to messages: one order for all chats. */
function buildMessages() {
    const chats = CHATS.map((plan) => ({ plan, sent: buildChat(plan) }));
    const single = chats
        .flatMap(({ sent }) => sent)
        .flatMap(({ attached }) => attached)
        .filter(canMove).length;
    const attachments = new Attachments(single);
    const messages = chats.flatMap(({ plan, sent }) =>
        sent.map((one, i) => {
            const items = one.attached.length
                ? attachments.items(one, plan, i)
                : attachments.extra(one, plan);
            return { plan, sent: one, items, id: 0 };
        }),
    );
    const random = new Random('numbers');
    let id = 1_204_310;
    for (const message of messages.toSorted((a, b) => a.sent.ts - b.sent.ts))
        message.id = id += random.int(1, 4);
    return messages;
}

/** Empties `out` and writes `catalog.sqlite` and `backup/` into it. The same every time. */
export async function buildDemo(out: string): Promise<Summary> {
    const messages = buildMessages();
    const entries = buildEntries();
    const writer = new Writer(out);
    const files: Record<string, number> = {};
    const known = new Set<string>();
    let bytes = 0;

    const random = new Random('fetch');
    const save = async (file: File, at: string): Promise<string> => {
        const hash = await writer.store(file, at);
        if (!known.has(hash)) {
            known.add(hash);
            files[file.ext] = (files[file.ext] ?? 0) + 1;
            bytes += file.data.byteLength;
        }
        return hash;
    };
    const result = (
        id: number,
        status: string,
        hash: string | null,
        item: Partial<Item>,
        run: ReturnType<typeof fetchedBy>,
    ) =>
        writer.insert('results', {
            att_id: id,
            status,
            sha256: hash,
            http_status: item.http ?? null,
            detail: item.detail ?? '',
            run_id: run.run.id,
            attempt: status === 'retryable' ? 3 : 1,
            updated_at: run.at,
        });

    // Each file is made once, and everything that is random is chosen before the parallel part.
    const recipes = new Map<string, Recipe>();
    const nameOf = (recipe: Recipe) => `${recipe.make} ${recipe.name}`;
    for (const { items } of messages)
        for (const { recipe } of items)
            if (recipe && !recipes.has(nameOf(recipe))) recipes.set(nameOf(recipe), recipe);
    const pictures = entries.filter(({ picture, lost }) => picture && !lost);
    const [made, drawn] = await withFolder(async (folder) => [
        await parallel([...recipes.values()].map((recipe) => () => make(recipe, folder))),
        await parallel(pictures.map((entry) => () => makePicture(entry))),
    ]);
    const fileOf = new Map([...recipes.keys()].map((name, i) => [name, made[i]!]));

    writer.insert('meta', { key: 'owner_id', value: String(ME.id) });
    for (const run of RUNS)
        writer.insert('runs', {
            run_id: run.id,
            command: run.command,
            started_at: run.started,
            finished_at: run.finished,
            status: run.status,
            params: JSON.stringify(run.params),
        });
    for (const { id, kind, title } of CHATS)
        writer.insert('conversations', { peer_id: id, kind, title });

    let attachment = 0;
    for (const { plan, sent, items, id } of messages) {
        const where = { peer_id: plan.id, msg_id: String(id) };
        writer.insert('messages', {
            ...where,
            sender_id: sent.from,
            sender_name: sent.name,
            is_self: Number(isOwn(sent.from)),
            ts_text: written(sent.ts),
            ts_iso: iso(sent.ts),
            ts: sent.ts,
            seq: id,
        });
        if (sent.text) writer.insert('message_text', { ...where, text: sent.text });
        for (const [ord, item] of items.entries()) {
            const number = ++attachment;
            const file = item.recipe && fileOf.get(nameOf(item.recipe))!;
            // As the links of VK, from which the app knows the shape of a picture.
            const size =
                file?.size && item.category === 'photo'
                    ? `?size=${file.size.w}x${file.size.h}`
                    : '';
            writer.insert('attachments', {
                att_id: number,
                ...where,
                ord,
                type: item.type,
                category: item.category,
                url: item.url && item.url + size,
                url_kind: item.urlKind,
            });
            if (!item.status) continue;
            const run = fetchedBy(sent.ts, random.next());
            const hash = file ? await save(file, run.at) : null;
            result(number, item.status, hash, item, run);
        }
    }

    const positions = new Map<string, number>();
    const keys = new Map<string, number>();
    for (const [i, entry] of entries.entries()) {
        const { section, picture, ts } = entry;
        const position = positions.get(section) ?? 0;
        positions.set(section, position + 1);
        const parts = [section, entry.group, entry.person, entry.url, ts, entry.title, entry.extra];
        const key = sha256(JSON.stringify(parts)).slice(0, 32);
        const number = keys.get(key) ?? 0;
        keys.set(key, number + 1);
        const address = picture?.name.replaceAll(' ', '-');
        writer.insert('entries', {
            id: i + 1,
            section,
            key,
            number,
            position,
            current: Number(entry.current),
            group_id: entry.group,
            album: entry.album,
            person_id: entry.person,
            title: entry.title,
            text: entry.text,
            url: entry.url,
            picture: address ? `https://example.com/picture/${address}` : '',
            ts_iso: isoOrNull(ts),
            ts: ts ?? 0,
            date_text: dateText(ts),
            extra: entry.extra,
            attachments: JSON.stringify(entry.attachments),
            hidden: Number(entry.hidden),
        });
        if (!picture) continue;
        const run = fetchedBy(ts!, random.next());
        // In `results`, an entry has its own number with a minus.
        if (entry.lost) result(-(i + 1), 'not_found_or_denied', null, { http: 404 }, run);
        else {
            const hash = await save(drawn[pictures.indexOf(entry)]!, run.at);
            result(-(i + 1), 'verified', hash, { http: 200 }, run);
        }
    }
    for (const [name, state, n] of buildCoverage(entries))
        writer.insert('coverage', { name, state, entries: n });
    writer.close(new Date(RUNS.at(-1)!.finished));
    return {
        catalog: writer.catalog,
        storage: writer.storage,
        chats: CHATS.length,
        messages: messages.length,
        attachments: attachment,
        entries: entries.length,
        files,
        bytes,
    };
}

if (import.meta.main) {
    const out = process.argv[2];
    if (!out) {
        console.error('usage: bun demo/data/build.ts <folder>, which is emptied first');
        process.exit(2);
    }
    const started = performance.now();
    const summary = await buildDemo(resolve(out));
    console.log(JSON.stringify(summary, null, 2));
    console.log(`${((performance.now() - started) / 1000).toFixed(1)} s`);
}
