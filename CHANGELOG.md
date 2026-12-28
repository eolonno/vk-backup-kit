# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `vkbackup serve`: a read-only web viewer with chats, media, galleries and search. See
  [docs/viewer.md](docs/viewer.md). It looks like the web app and brings its own fonts.
- `index` keeps the message texts in the catalog, with full-text search. Existing catalogs are
  upgraded; run `index` once to add the texts, or set `export.index_text = false`.
  Version 0.1.0 cannot open an upgraded catalog.
- `index` also saves the pages next to the chats: profile, friends, gifts, comments, photos, likes,
  bookmarks, music and more. Contact data, payments, bans and support requests are left out, and
  `status` lists pages that were not read. Existing
  catalogs are upgraded; the worker reads the last archive once more, if it is still in its folder.
  Update the worker and both viewers together.
- People in the web app: everyone in the archive with search, and a page per person with their chats,
  gifts, comments, earlier names and since when you are friends. Names in chats lead there.
- Archive in the web app: your profile, gifts, photos, comments, likes, bookmarks and the other pages
  of the archive, each with search, and which files were read. Contact data is left out.
- The pages of the web app use the whole width of the screen: lists in columns and photos as
  a grid. The coverage page links to the download.
- The web app reads `vkbackup.toml` as well and has the same names for its variables as the command
  line. The older names still work.
- `compose.yaml` keeps all settings in `config/vkbackup.toml`, which the first start creates. Variables
  in `.env` still work and win. If you mounted a file over `/etc/vkbackup/vkbackup.toml`, copy it to
  `config/vkbackup.toml`; the containers stop with a message until the mount is removed. Add
  `upload = true` under `[publish]` to it, because `compose.yaml` does not set that any more. Update
  `compose.yaml` and the images together.
- The web app is also in Russian. It follows the language of the browser, and a button changes it.
- `fetch` also gets the pictures of gifts, albums and the profile, and the archive pages show them.
- `vkbackup config` shows every setting and where its value comes from, without passwords.
- `open_range` for storage backends, with a default for existing plugins.
- `compose.yaml` with the web app and the worker, and ready-made images. See
  [docs/docker.md](docs/docker.md).
- Environment variables for the storage backend and the viewer.
- A JSON Schema for `vkbackup.toml`, for completion and checks in editors. See
  [docs/configuration.md](docs/configuration.md#help-in-your-editor).
- `storage.id`: keeps the name of a storage in the catalog when its path or remote name changes.
  Commands that write now stop if the catalog has files, but does not know the configured storage.
  `enriched.id` does the same for a separate backend of enriched copies, and `status` lists the names.
- `[publish]`: a finished copy of the catalog after every run, for the web app and in the storage.
  `vkbackup publish` makes it at any time, `vkbackup restore-catalog` brings it back.
- `vkbackup worker`: imports archives that appear in a folder and keeps the published catalog up to
  date.
- The worker can start `retry` and `verify` at planned times, see
  [docs/configuration.md](docs/configuration.md#schedule). Nothing is planned by default. The rules are
  in `[schedule]` of `vkbackup.toml`; the worker moves those of an earlier build there. In your own
  Compose file, let the worker write to the folder of that file.
- `worker.socket`: other programs can start and stop imports, downloads and checks in the worker. Off
  by default. `compose.yaml` turns it on, and the web app has a Backup page for it.
- `/settings` on the socket of the worker shows and changes `vkbackup.toml`. Lines that may contain a
  password are hidden. Storage, paths, programs and network access can only be changed in the file.
- Settings in the web app: a page for everyday choices, and an Advanced page with the whole
  `vkbackup.toml`. The web app uses changes in the file without a restart.
- `--chats` for `plan` and `fetch`: only the chats with these numbers. Jobs of the worker can have them
  too, and `/plan` on its socket says how large a download would be.
- `/upload` on the socket of the worker puts an archive into the import folder, up to
  `worker.max_upload_mb`. In `compose.yaml` the worker can now write to that folder. The Backup page
  has a button for it.
- Commands end cleanly on SIGTERM, and a run that was killed is no longer listed as running.
- The web app and `vkbackup serve` have no login. They are for private networks only, and refuse
  requests from other websites and under unknown host names. If `VKBACKUP_VIEWER_USER`,
  `VKBACKUP_VIEWER_PASSWORD` or `viewer.basic_auth_*` of an earlier build is still set, they do not
  start and say so.
- `web/`: a web app on Bun and SvelteKit with chats, galleries, search and statistics. See
  [docs/web.md](docs/web.md). Without a catalog it shows a setup page that follows the import.
- The web app works under any path, such as `example.org/backup/`, without a setting. See
  [docs/web.md](docs/web.md#under-a-path).

### Fixed

- `fetch` and the worker could hang for ever if they were stopped at an unlucky moment.
- An archive with a page that unpacks to more than 20 MB, or that uses another compression than VK, is
  refused, instead of filling the memory.
- Damaged numbers and page data in an archive no longer end an import with a traceback, which made the
  worker try the same archive again and again.
- One invalid link, or a damaged list of files in the ZIP, no longer does the same.
- A folder without read permission in an unpacked archive was left out without a word, with all chats
  in it. The import now stops and names the top folder. `organize` on a local storage no longer takes
  the files in such a folder for deleted ones.

## [0.1.0] - 2026-12-23

First release.

### Added

- Parser for VK data exports (ZIP or folder) and a SQLite catalog.
- Resumable `fetch` with pacing, backoff, `Retry-After` support and a circuit breaker.
- Downloads of direct links, and with a logged-in session of documents, photos and videos.
- Storage backends `local` and `rclone`, with verification by read-back.
- XMP sidecars, and enriched copies of JPEG photos and videos in a configurable folder layout.
- `plan`, `status`, `report`, `verify`, `organize` and `doctor` commands.
- Redacted console and JSON logs, and metrics for every run.
- Plugins for storage backends, resolvers and enrichers.

[Unreleased]: https://github.com/eolonno/vk-backup-kit/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/eolonno/vk-backup-kit/releases/tag/v0.1.0
