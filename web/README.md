# VK backup web app

A site for a backup made with `vkbackup`: chats, media, search and statistics. SvelteKit (Svelte 5)
and Tailwind CSS on Bun. Python makes the backup and the catalog; this app only reads them, and can
ask `vkbackup worker` to start or stop a job.

To run it on your own backup, see [docs/web.md](../docs/web.md). This page is for development.

## Setup

Needs [Bun](https://bun.sh) 1.4 or newer.

```bash
bun install
bun run fixture          # sample data in sample.local/, prints two variables
export VKBACKUP_CATALOG=... VKBACKUP_LOCAL_ROOT=...
bun run dev
```

| Script                           | What it does                                                                     |
| -------------------------------- | -------------------------------------------------------------------------------- |
| `bun run dev`                    | Development server                                                               |
| `bun run build`, `bun run start` | Production build, and run it                                                     |
| `bun run check`                  | Types, in TypeScript and Svelte files                                            |
| `bun run lint`, `bun run format` | ESLint and Prettier                                                              |
| `bun run test`                   | Unit tests, against a generated catalog                                          |
| `bun run test:e2e`               | Browser tests against the build. Once before: `bunx playwright install chromium` |

## Structure

```text
src/
  hooks.server.ts        who may read and change something, headers, request log
  routes/                pages, and the JSON API under api/v1/
  lib/
    server/
      config/            `vkbackup.toml` and environment variables, validated
      db/                opens the catalog read-only and checks its version
      repositories/      all SQL
      services/          combines repositories for pages and API
      storage/           local folder or rclone, with byte ranges
      thumbs/            thumbnails and their disk cache
    features/            statistics pages, one folder each
    components/          chat, media, charts, shell; ui/ is shadcn-svelte
    i18n/                all texts of the interface, and formats
    types/api.ts         what the API returns, shared with the browser
```

A few things to know before changing something:

- The address is the state. Filters, the open picture and the target message are in the URL.
- The site works under any path. Addresses of its own go through `link()` in `lib/links.ts`, and
  `tests/e2e/prefix.spec.ts` opens every page behind a proxy with a path.
- When the catalog is first read, all counts are collected in one pass (`repositories/snapshot.ts`).
  They stay in memory until the file changes.
- Lists are paged by the last seen item, never by offset.
- Message texts are only ever text nodes. `{@html}` is a lint error.
- The catalog schema belongs to `src/vkbackup/catalog.py`. A test fails if its version changes
  without `db/catalog.ts`.

## Add a statistics page

1. Create `src/lib/features/<id>/server.ts`. It gets the snapshot and returns plain data:

   ```ts
   import type { ArchiveLoader } from '#lib/server/features.ts';

   export interface WeekendData {
     share: number;
   }

   export const load: ArchiveLoader<WeekendData> = ({ snapshot }) => {
     // Counts are in `snapshot`; for anything else, query `app.catalog`.
     return { share: 0 };
   };
   ```

2. Create `Weekend.svelte` next to it. It receives `data`. Charts are in `components/charts`.
3. Add the texts to `en.ts` and `ru.ts` in `src/lib/i18n/`, here `weekend: { title: 'Weekends' }`.
4. Create `index.ts`:

   ```ts
   export const weekend = defineFeature<WeekendData>({
     id: 'weekend',
     scope: 'archive', // or 'chat' for a page of every chat
     title: () => t.weekend.title,
     page: () => import('./Weekend.svelte'),
   });
   ```

5. Add `weekend` to the list in `src/lib/features/registry.ts`.

The page is now at `/stats/weekend`, in the navigation, in the command palette, and as JSON at
`/api/v1/stats/weekend`. Results for the whole archive are cached until the catalog changes.

## Languages

English and Russian. The server takes the choice of the visitor from a cookie, or else the language of
the browser, and writes it into `<html lang>`, where the browser reads it.

`t` and the formats depend on the request. Use them while a page is drawn, never when a module is
loaded: that happens once for all visitors.

To add a language, translate `src/lib/i18n/en.ts` into a file of the same type, add it to
`language.ts`, to `MESSAGES` in `index.ts`, and to `UNITS` and `ROUGHLY` in `format.ts`.
