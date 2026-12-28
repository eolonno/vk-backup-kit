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
| `VKBACKUP_WORKER_SOCKET`                           |                                         | Where `vkbackup worker` takes jobs                    |
| `VKBACKUP_STORAGE_BACKEND`                         | `local`                                 | `local` or `rclone`                                   |
| `VKBACKUP_LOCAL_ROOT`                              |                                         | Backup folder, for `local`                            |
| `VKBACKUP_RCLONE_REMOTE`                           |                                         | For `rclone`, such as `store:Backups/VK`              |
| `VKBACKUP_RCLONE_BIN`                              | `rclone`                                | The rclone program                                    |
| `VKBACKUP_CACHE_DIR`                               | a temporary folder                      | Thumbnails                                            |
| `VKBACKUP_THUMB_CACHE_MB`                          | `500`                                   | Size limit of the thumbnails                          |
| `VKBACKUP_TIMEZONE`                                | `UTC+03:00`                             | For all times, such as `Europe/Berlin`                |
| `VKBACKUP_PREFER_ENRICHED`                         | `true`                                  | Show the copies with added metadata, if there are any |
| `VKBACKUP_VIEWER_ALLOWED_HOSTS`                    |                                         | Names under which the site is opened, see below       |
| `LOG_LEVEL`                                        | `info`                                  | `debug`, `info`, `warn`, `error` or `silent`          |
| `HOST`, `PORT`                                     | `0.0.0.0`, `3000` (`8080` in the image) | Address of the server                                 |

rclone reads its own variables, such as `RCLONE_CONFIG` or `RCLONE_CONFIG_STORE_TYPE`.

In the image, `VKBACKUP_CATALOG_REMOTE` (such as `store:Backups/VK/catalog.sqlite`) downloads the
catalog at every start if the remote one is newer. It needs a writable `/data`. If the download
fails, the last catalog is used.

The site answers only to IP addresses, names without a dot such as `nas`, `localhost` and names that
end with `.localhost`. If you open it under another name, such as `vk.example.org` or `nas.local`, put
that name into `VKBACKUP_VIEWER_ALLOWED_HOSTS`; several are separated by commas. This keeps other
websites from reading your messages and starting backups through your browser. It relies on your own
network: whoever controls the names there could still point one of them to the site.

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
both tabs, it keeps your choice and names the other one. A job that was missed, for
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
