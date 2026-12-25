import {
    SECTIONS,
    type ArchiveEntry,
    type ArchiveOverview,
    type ArchivePage,
    type SectionId,
} from '#lib/types/api.ts';
import { matcher } from '#lib/utils/filter.ts';
import type { Catalog } from '../db/catalog.ts';
import { memo, type SnapshotRepository } from '../repositories/snapshot.ts';
import type { Clock } from '../time.ts';
import type { PeopleService } from './people.ts';

const PAGE = 60;

interface Row {
    id: number;
    group_id: string;
    album: string;
    person_id: number | null;
    title: string;
    text: string | null;
    url: string;
    ts: number;
    extra: string;
    attachments: string;
    current: number;
    hidden: number;
}

/** The addresses come from the archive, so they could be anything. */
function webPage(url: string): string | null {
    const parsed = URL.parse(url);
    return parsed && /^https?:$/.test(parsed.protocol) ? parsed.href : null;
}

export class ArchiveService {
    constructor(
        private readonly catalog: Catalog,
        private readonly snapshots: SnapshotRepository,
        private readonly people: PeopleService,
        private readonly clock: Clock,
    ) {}

    async overview(): Promise<ArchiveOverview> {
        return memo(await this.snapshots.get(), 'archive', () => {
            const { db } = this.catalog;
            const counts = new Map(
                db
                    .query<{ section: string; entries: number; old: number }, []>(
                        `SELECT section, SUM(current) AS entries, SUM(NOT current) AS old
                         FROM entries GROUP BY section`,
                    )
                    .all()
                    .map(({ section, entries, old }) => [section, { entries, old }]),
            );
            const files: Record<string, number> = {};
            const unread: string[] = [];
            for (const { name, state } of db
                .query<{ name: string; state: string }, []>(
                    'SELECT name, state FROM coverage ORDER BY name',
                )
                .all()) {
                files[state] = (files[state] ?? 0) + 1;
                if (state === 'unknown' || state === 'damaged') unread.push(name);
            }
            return {
                sections: SECTIONS.flatMap((id) => {
                    const found = counts.get(id);
                    return found ? [{ id, ...found }] : [];
                }),
                files,
                unread,
            };
        });
    }

    /** The newest first. Without dates, in the order of the archive. */
    async #rows(section: SectionId): Promise<Row[]> {
        return memo(await this.snapshots.get(), `archive:${section}`, () =>
            this.catalog.db
                .query<Row, [string]>(
                    `SELECT id, group_id, album, person_id, title, text, url, ts, extra,
                        attachments, current, hidden
                     FROM entries WHERE section = ?
                     ORDER BY ts DESC, position, id`,
                )
                .all(section),
        );
    }

    async section(
        section: SectionId,
        filter: { text?: string; group?: string; old?: boolean; page?: number },
    ): Promise<ArchivePage> {
        const { text = '', group, old = false } = filter;
        const all = await this.#rows(section);
        const rows = all.filter((row) => (row.current === 0) === old);
        const groups = new Map<string, ArchivePage['groups'][number]>();
        for (const row of rows) {
            if (!row.group_id) continue;
            const known = groups.get(row.group_id);
            if (known) known.entries++;
            else
                groups.set(row.group_id, {
                    id: row.group_id,
                    title: row.album || row.group_id,
                    entries: 1,
                });
        }
        const matches = matcher(text);
        const found = rows.filter(
            (row) =>
                (group === undefined || row.group_id === group) &&
                matches([row.title, row.text ?? '', row.extra, row.album, row.url].join('\n')),
        );
        const pages = Math.max(1, Math.ceil(found.length / PAGE));
        const page = Math.min(filter.page ?? 1, pages);
        const shown = found.slice((page - 1) * PAGE, page * PAGE);
        return {
            entries: await Promise.all(shown.map((row) => this.#shape(row))),
            total: found.length,
            page,
            pages,
            old: all.filter((row) => row.current === 0).length,
            groups: [...groups.values()].sort((a, b) => b.entries - a.entries),
        };
    }

    async #shape(row: Row): Promise<ArchiveEntry> {
        const attachments = JSON.parse(row.attachments) as [string, string][];
        const known = row.person_id !== null && (await this.people.has(row.person_id));
        return {
            id: row.id,
            title: row.title,
            text: row.text,
            extra: row.extra,
            album: row.album,
            link: webPage(row.url),
            person: known ? row.person_id : null,
            date: row.ts ? this.clock.date(row.ts) : null,
            attachments: attachments.map(([title, url]) => ({ title, link: webPage(url) })),
            current: row.current === 1,
            hidden: row.hidden === 1,
        };
    }
}
