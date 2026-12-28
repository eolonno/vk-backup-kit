# The web app

A site for browsing your backup: chats with their photos, voice messages and videos, a gallery per
chat, search in all messages, people, the rest of the archive, and statistics. It lives in
[`web/`](../web) and runs on [Bun](https://bun.sh). The pages only read. Only the Backup page can
also start and stop jobs of the worker and take a new archive, see
[below](#start-backups-from-the-site).

[`vkbackup serve`](viewer.md) is the smaller alternative that needs nothing but Python.

> **Anyone who can open the site can read your messages and start backups.** There is no login. Keep it
> on your own computer, your home network or a VPN, and never publish it on the internet.

## Before the first start

The app needs the catalog that `vkbackup index` writes, with message texts for the search. Without one
it shows a setup page, and opens the chats as soon as the catalog appears. If the site says that the
catalog cannot be read, it may be too old: run `vkbackup index` once. The log has the exact reason.

## Run it

With Docker, see [the Docker guide](docker.md).

Without Docker:

```bash
cd web
bun install && bun run build
HOST=127.0.0.1 PORT=8080 \
VKBACKUP_CONFIG=/path/to/vkbackup.toml \
    bun run start
```

Then open <http://127.0.0.1:8080/>. Set `HOST` as shown: without it the server listens on all
network interfaces.

## Settings

The site reads the same `vkbackup.toml` as the command line. Set `VKBACKUP_CONFIG` to its path. Without
the file, or for single settings, use environment variables: they win over the file, and empty ones count
as not set. All keys are in the [configuration reference](configuration.md).

The site uses changes in the file without a restart. If the changed file has a mistake, the site keeps
the settings from before and writes the reason to its log. Changed variables need a restart, and the
worker needs one for `worker.socket` and `state.dir`. The site also ignores a file without any settings
while it runs, because an editor may be writing it.

With a worker, you can also change settings on the site, under **Backup**:

- **Settings** has the everyday choices, such as what is downloaded, how fast, and the time zone.
- **Advanced** shows the whole `vkbackup.toml`.

Both save to the same file. The worker checks every change, and keeps the version before as
`vkbackup.toml.previous`. The site has no login, so storage, folders, programs and network access can
only be changed in the file itself. Lines that may contain a password are shown as `#:hidden 1`. A
setting that comes from a variable is locked, and the page names the variable.

| Key in the file | Variable | Default | Meaning |
| --- | --- | --- | --- |
| `publish.path`, else `state.dir` | `VKBACKUP_CATALOG` | `state/catalog.sqlite` | The catalog |
| `worker.status_file` | `VKBACKUP_STATUS_FILE` | | Written by `vkbackup worker`; the setup page shows it |
| `worker.socket` | `VKBACKUP_WORKER_SOCKET` | | Where `vkbackup worker` takes jobs |
| `storage.backend` | `VKBACKUP_STORAGE_BACKEND` | `local` | `local` or `rclone` |
| `storage.options.path` | `VKBACKUP_STORAGE_PATH` | | Backup folder, for `local` |
| `storage.options.remote` | `VKBACKUP_RCLONE_REMOTE` | | For `rclone`, such as `store:Backups/VK` |
| `storage.options.config` | `VKBACKUP_RCLONE_CONFIG` | rclone's default | Path of the rclone config file |
| `storage.options.binary` | `VKBACKUP_RCLONE_BIN` | `rclone` | The rclone program |
| `storage.options.extra_args` | | | More arguments for every call of rclone |
| `viewer.cache_dir` | `VKBACKUP_VIEWER_CACHE_DIR` | a temporary folder | Thumbnails |
| `viewer.thumb_cache_mb` | `VKBACKUP_VIEWER_THUMB_CACHE_MB` | `500` | Size limit of the thumbnails |
| `viewer.timezone`, else `export.timezone` | `VKBACKUP_VIEWER_TIMEZONE`, else `VKBACKUP_TIMEZONE` | `UTC+03:00` | For all times, such as `Europe/Berlin` |
| `viewer.prefer_enriched` | `VKBACKUP_VIEWER_PREFER_ENRICHED` | `true` | Show the copies with added metadata, if there are any |
| `viewer.allowed_hosts` | `VKBACKUP_VIEWER_ALLOWED_HOSTS` | | Names under which the site is opened, see below |
| `logging.level` | `VKBACKUP_LOG_LEVEL` or `LOG_LEVEL` | `info` | `debug`, `info`, `warning` or `error`, also `silent`; `LOG_LEVEL` wins |
| | `HOST`, `PORT` | `0.0.0.0`, `3000` (`8080` in the image) | Address of the server; `viewer.host` and `viewer.port` are for `vkbackup serve` |

Without a file, the catalog is `../state/catalog.sqlite`. `VKBACKUP_PUBLISH_PATH` and
`VKBACKUP_STATE_DIR` work as on the command line, but `VKBACKUP_CATALOG` wins. The image has a
small settings file of its own for the catalog, the backup folder and the thumbnails. Your own file
replaces it, so name these places there as well, or set their variables as `compose.yaml` does.

The older names `VKBACKUP_LOCAL_ROOT`, `VKBACKUP_CACHE_DIR`, `VKBACKUP_THUMB_CACHE_MB` and
`VKBACKUP_PREFER_ENRICHED` still work, and win over the new ones.

If `enriched.backend` is set, the enriched copies have a storage of their own. The site cannot read that
one and shows the originals.

rclone reads its own variables, such as `RCLONE_CONFIG` or `RCLONE_CONFIG_STORE_TYPE`.

In the image, `VKBACKUP_CATALOG_REMOTE` (such as `store:Backups/VK/catalog.sqlite`) downloads the
catalog at every start if the remote one is newer. It needs a writable `/data`. If the download
fails, the last catalog is used.

The site answers only to IP addresses, names without a dot such as `nas`, `localhost` and names that end
with `.localhost`. If you open it under another name, such as `vk.example.org` or `nas.local`, put that
name into `viewer.allowed_hosts` or `VKBACKUP_VIEWER_ALLOWED_HOSTS`; there, several are separated by
commas. This keeps other websites from reading your messages and starting backups through your browser.
It relies on your own network: whoever controls the names there could still point one of them to the
site.

## Start backups from the site

The Backup page shows what the worker does, and starts and stops imports, downloads, checks of the
stored files and updates of the metadata. It needs two things:

- `vkbackup worker`, which `compose.yaml` runs next to the site,
- `VKBACKUP_WORKER_SOCKET` for both, which `compose.yaml` sets as well.

Everyone who can open the site can start jobs. Without the variable, the site only reads.

A download can be limited to some types of files and some chats. **Estimate** tells how many
files it would request and about how long the pauses between the requests take. It asks VK for nothing.

**Upload an archive** sends the ZIP file from VK to the worker, which imports it like one from the
`import` folder. Keep the page open until it is done. The limit is `worker.max_upload_mb`, see
[configuration.md](configuration.md#worker). Outside of the ready-made image, also set
`BODY_SIZE_LIMIT=Infinity` for the site, or it refuses everything above 512 KB. A reverse proxy can have
a limit of its own, such as `client_max_body_size` in nginx.

**Schedule** lets the worker try failed files again, or check the stored files, every day, week or month.
Nothing is planned until you save something there. If the schedule was changed in another tab, the page
shows the change first and saves nothing until you press **Save** again. For a job that you changed in
both tabs, it keeps your choice and names the other one. The schedule is in `[schedule]` of
`vkbackup.toml`, so you can edit it there as well. A job that was missed, for
example because the computer was off, starts once when the worker runs again.

Downloads from VK start only when you press a button or plan them, keep the limits in `[fetch]`, and
never use your VK session. No job deletes files. A stopped job keeps what is done so far.

A reverse proxy must pass on the `Host` header unchanged. Otherwise the site takes your own requests for
those of another website and refuses them.

## Under a path

The site can live under a path, such as `https://example.org/backup/`. Nothing has to be set for
that, but the proxy must remove the path before it passes a request on. In nginx, both slashes at the
end do this:

```nginx
location /backup/ {
    proxy_pass http://127.0.0.1:8080/;
    proxy_set_header Host $http_host;
}
```

## Good to know

- The site is in English or Russian, by the language of your browser. The button next to the name of
  the site changes it, and a cookie remembers that. Texts from the archive such as "left the chat",
  reasons of failed runs, the log and the API stay as they are. Empty date fields follow the browser.
- People lists everyone who wrote in one of your chats or is in your friends, requests, subscriptions
  or gifts. You are not in it yourself. Friends and gifts need an archive that was imported with this
  version.
- Archive has everything else, such as your profile, gifts, comments and likes. What the newest
  archive no longer has is kept behind a link of its own. Phone numbers, email addresses, payments and
  support requests are not shown.
- Pictures of gifts, albums and your profile are only links in the archive. They appear after a
  download from the Backup page that includes photos of all chats.
- After a start or a new catalog, the counts are read once. With a million messages this takes
  about six seconds.
- Thumbnails are made when they are first seen. From a slow remote, the first look at a gallery takes
  a while.
- `GET /healthz` answers under every host name, for health checks: `ok`, or `setup` until the
  first import is finished. A catalog that is lost or cannot be read later is an error.
- The JSON API under `/api/v1/` has the same data as the pages.
- With `VKBACKUP_WORKER_SOCKET`, `POST /api/v1/backup/jobs` and `/api/v1/backup/stop` start
  and stop jobs of the worker, and `/api/v1/backup/plan` estimates a download, see
  [configuration.md](configuration.md#worker). They accept JSON, and only from pages of this site.
  `/api/v1/backup/upload` takes a ZIP file as `application/zip` under the same rules.
  Everything else is read-only.

## Keyboard

| Key                  |                           |
| -------------------- | ------------------------- |
| `Ctrl K` or `Cmd K`  | Jump to a chat or page    |
| `/`                  | Search                    |
| Arrow keys, `j`, `k` | Next and previous picture |
| `+`, `-`, `0`        | Zoom                      |
| `Esc`                | Close                     |
