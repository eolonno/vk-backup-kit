# The web app

A site for browsing your backup: chats with their photos, voice messages and videos, a gallery per
chat, search in all messages, and statistics. It lives in [`web/`](../web) and runs on
[Bun](https://bun.sh). The pages only read. With a login, the Backup page can also start and stop jobs
of the worker and take a new archive, see [below](#start-backups-from-the-site).

[`vkbackup serve`](viewer.md) is the smaller alternative that needs nothing but Python.

> **Anyone who can open the site can read your messages.** Keep it on your own computer, your home
> network or a VPN. Do not publish it on the internet, not even with the built-in login.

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
VKBACKUP_CATALOG=/path/to/state/catalog.sqlite VKBACKUP_LOCAL_ROOT=/path/to/backup \
    bun run start
```

Then open <http://127.0.0.1:8080/>. Set `HOST` as shown: without it the server listens on all
network interfaces.

## Settings

All settings are environment variables. Empty ones count as not set.

| Variable                                           | Default                                 | Meaning                                               |
| -------------------------------------------------- | --------------------------------------- | ----------------------------------------------------- |
| `VKBACKUP_CATALOG`                                 | `../state/catalog.sqlite`               | The catalog                                           |
| `VKBACKUP_STATUS_FILE`                             |                                         | Written by `vkbackup worker`; the setup page shows it |
| `VKBACKUP_WORKER_SOCKET`                           |                                         | Where `vkbackup worker` takes jobs. Needs a login     |
| `VKBACKUP_STORAGE_BACKEND`                         | `local`                                 | `local` or `rclone`                                   |
| `VKBACKUP_LOCAL_ROOT`                              |                                         | Backup folder, for `local`                            |
| `VKBACKUP_RCLONE_REMOTE`                           |                                         | For `rclone`, such as `store:Backups/VK`              |
| `VKBACKUP_RCLONE_BIN`                              | `rclone`                                | The rclone program                                    |
| `VKBACKUP_CACHE_DIR`                               | a temporary folder                      | Thumbnails                                            |
| `VKBACKUP_THUMB_CACHE_MB`                          | `500`                                   | Size limit of the thumbnails                          |
| `VKBACKUP_TIMEZONE`                                | `UTC+03:00`                             | For all times, such as `Europe/Berlin`                |
| `VKBACKUP_PREFER_ENRICHED`                         | `true`                                  | Show the copies with added metadata, if there are any |
| `VKBACKUP_VIEWER_ALLOWED_HOSTS`                    |                                         | Names under which the site is opened, see below       |
| `VKBACKUP_VIEWER_USER`, `VKBACKUP_VIEWER_PASSWORD` |                                         | Asks for a login. Set both or neither                 |
| `LOG_LEVEL`                                        | `info`                                  | `debug`, `info`, `warn`, `error` or `silent`          |
| `HOST`, `PORT`                                     | `0.0.0.0`, `3000` (`8080` in the image) | Address of the server                                 |

rclone reads its own variables, such as `RCLONE_CONFIG` or `RCLONE_CONFIG_STORE_TYPE`.

In the image, `VKBACKUP_CATALOG_REMOTE` (such as `store:Backups/VK/catalog.sqlite`) downloads the
catalog at every start if the remote one is newer. It needs a writable `/data`. If the download
fails, the last catalog is used.

Without a login, the site answers only to IP addresses, names without a dot such as `nas`, and
`localhost`. If you open it under another name, such as `vk.example.org` or `nas.local`, put that name
into `VKBACKUP_VIEWER_ALLOWED_HOSTS`; several are separated by commas. This keeps other websites from
reading your messages through your browser.

## Start backups from the site

The Backup page shows what the worker does, and starts and stops imports, downloads, checks of the
stored files and updates of the metadata. It needs three things:

- `vkbackup worker`, which `compose.yaml` runs next to the site,
- `VKBACKUP_WORKER_SOCKET` for both, which `compose.yaml` sets as well,
- a login: set `VKBACKUP_VIEWER_USER` and `VKBACKUP_VIEWER_PASSWORD`. Everyone who knows it can start
  jobs.

A download can be limited to some types of files and some chats. **Estimate** tells how many
files it would request and about how long the pauses between the requests take. It asks VK for nothing.

**Upload an archive** sends the ZIP file from VK to the worker, which imports it like one from the
`import` folder. Keep the page open until it is done. The limit is `worker.max_upload_mb`, see
[configuration.md](configuration.md#worker). Outside of the ready-made image, also set
`BODY_SIZE_LIMIT=Infinity` for the site, or it refuses everything above 512 KB. A reverse proxy can have
a limit of its own, such as `client_max_body_size` in nginx.

**Schedule** lets the worker try failed files again, or check the stored files, every day, week or month.
Nothing is planned until you save something there. If the schedule was changed in another tab, the page
shows the change first and saves nothing until you press **Save** again. A job that was missed, for
example because the computer was off, starts once when the worker runs again.

Downloads from VK start only when you press a button or plan them, keep the limits in `[fetch]`, and
never use your VK session. No job deletes files. A stopped job keeps what is done so far.

A reverse proxy must pass on the `Host` header unchanged. Otherwise the site takes your own requests for
those of another website and refuses them.

## Good to know

- After a start or a new catalog, the counts are read once. With a million messages this takes
  about six seconds.
- Thumbnails are made when they are first seen. From a slow remote, the first look at a gallery takes
  a while.
- The built-in login is HTTP Basic. Without HTTPS the password can be read on the network.
- After ten different wrong logins, an address has to wait for a minute, also with the right one.
  Behind a reverse proxy, and with some Docker setups, all visitors share one address.
- `ADDRESS_HEADER=X-Real-IP` makes the site use the address in that header. Set it only if visitors
  can reach the site through the proxy alone, and the proxy replaces the header. Otherwise anyone can
  send a new address with every guess, and there is no limit.
- `GET /healthz` answers without a login, for health checks: `ok`, or `setup` until the
  first import is finished. A catalog that is lost or cannot be read later is an error.
- The JSON API under `/api/v1/` has the same data as the pages, and the same login.
- With `VKBACKUP_WORKER_SOCKET` and a login, `POST /api/v1/backup/jobs` and `/api/v1/backup/stop` start
  and stop jobs of the worker, and `/api/v1/backup/plan` estimates a download, see
  [configuration.md](configuration.md#worker). They accept JSON, and only from pages of this site.
  `/api/v1/backup/upload` takes a ZIP file as `application/zip` under the same rules.
  Without a login they are refused. Everything else is read-only.

## Keyboard

| Key                  |                           |
| -------------------- | ------------------------- |
| `Ctrl K` or `Cmd K`  | Jump to a chat or page    |
| `/`                  | Search                    |
| Arrow keys, `j`, `k` | Next and previous picture |
| `+`, `-`, `0`        | Zoom                      |
| `Esc`                | Close                     |
