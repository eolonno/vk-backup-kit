# The demo

The web app with two years of made-up data, at <https://eolonno.github.io/vk-backup-kit/>. All people,
messages and pictures are generated.

This folder exists only in the branch `demo`. `.github/workflows/demo.yml` merges every change of
`main` into it, then builds, tests and publishes the result. Changes to the demo itself go to this
branch, and changes to the app to `main`. Keep everything in this folder, so that merges have no
conflicts.

## How it works

GitHub Pages only delivers files. So the server of the web app runs in the browser, as a service
worker that answers the requests of the pages. `runtime/` replaces what it needs from Bun and Node:
SQLite is the official WebAssembly build, and files come from the host. The app itself is unchanged,
apart from the upload of an archive, which `app/` replaces.

| Folder     | What it has                                                                |
| ---------- | -------------------------------------------------------------------------- |
| `data/`    | Generates the catalog and the files, always the same for the same versions |
| `runtime/` | The service worker, and a worker for the Backup page that only pretends    |
| `pages/`   | The first page, which installs the service worker, and the note on top     |
| `tests/`   | Browser tests against the finished files                                   |

## Try it

Needs Bun, Python 3 and FFmpeg.

```bash
cd web && bun install
bun test demo/data      # the data
cd demo && bun install
bun run build           # writes dist/; --keep-data uses the last data again
bun run start           # http://localhost:4180/vk-backup-kit/
bun run test            # DEMO_BROWSERS=chromium for only one browser
```
