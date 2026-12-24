# The viewer

`vkbackup serve` shows the backup in a web browser: your chats with photos, voice messages, videos
and documents in place, and a search over all messages. It only reads. Nothing in the catalog or the
backup is changed.

```bash
vkbackup index     # once, if the catalog is from version 0.1.0: adds the message texts
vkbackup serve     # http://127.0.0.1:8080/
```

`--host` and `--port` override the config.

> **Everyone who can open the page can read your messages.** Keep the viewer on your computer or your
> home network. For access from outside, use a VPN or a reverse proxy that asks for a login. Never
> put it on the open internet.

## What you can do

- **Chats:** find one by title or kind. The most recent is on top.
- **Messages:** scroll in both directions, or pick a date. The time of a message is a link to it.
- **Media:** all photos and videos of a chat, newest first.
- **Search:** type a few words or the beginnings of words. `"quotes"` find an exact phrase. `е` and
  `ё` count as the same letter.
- **Overview:** what is stored, what is missing, and which chats are the largest.

Files that are not in the backup have a note with the reason, such as "Deleted from VK". Stickers and
the contents of forwarded messages are not in VK's archive, so the viewer cannot show them.

| Key | Action |
| --- | --- |
| `/` | Search |
| `←` `→` | Previous and next photo or video |
| `Esc` | Close the photo |

## Settings

They are in the [`[viewer]`](configuration.md#viewer) section. The ones you are most likely to need:

```toml
[viewer]
host = "0.0.0.0"            # reachable from your network
timezone = "Europe/Berlin"  # default: the time zone of the export
basic_auth_user = "me"      # with the password in VKBACKUP_VIEWER_PASSWORD
```

Without a login, the viewer answers only to IP addresses, names without a dot such as `nas`, and
`localhost`, so that other websites cannot read your messages through your browser. If you open it
under another name, add that name to `allowed_hosts`.

The login is sent without encryption unless a proxy adds HTTPS. It keeps out other people in your
network, and is not enough for the internet. After ten different wrong logins, an address has to wait
for a minute, also with the right one. Behind a reverse proxy, all visitors share its address.

If you do not want message texts in the catalog, set `export.index_text = false` and run
`vkbackup index`. The viewer then shows media without texts, and search finds nothing.

## Docker

[The Docker guide](docker.md#the-small-viewer) has the simplest way: the viewer next to the web app.

To run only the viewer, for example on another machine than the backup:

```bash
docker run -d --name vk-viewer --user "$(id -u):$(id -g)" -p 127.0.0.1:8080:8080 \
    -v /path/to/state:/data:ro -v /path/to/backup:/backup:ro \
    ghcr.io/eolonno/vk-backup-kit:edge
```

Every setting has an [environment variable](configuration.md#environment-variables).

### Backup on a server

The container can read the backup through rclone. Define the remote with environment variables
instead of a config file: rclone reads `RCLONE_CONFIG_<NAME>_<OPTION>` for a remote called `<name>`.

```yaml
environment:
  VKBACKUP_STORAGE_BACKEND: rclone
  VKBACKUP_RCLONE_REMOTE: "store:Backups/VK"
  RCLONE_CONFIG_STORE_TYPE: webdav
  RCLONE_CONFIG_STORE_URL: "https://cloud.example.org/dav"
  RCLONE_CONFIG_STORE_VENDOR: other
  RCLONE_CONFIG_STORE_USER: "${STORE_USER}"
  RCLONE_CONFIG_STORE_PASS: "${STORE_PASS}"
```

rclone expects the password in its own format, which `rclone obscure` prints. That format is easy to
reverse, so treat it like the password. An account that can only read is enough.

The catalog can come from the same place. Upload a copy made by SQLite, because recent changes may
still be in a second file, `catalog.sqlite-wal`:

```bash
sqlite3 state/catalog.sqlite ".backup catalog-copy.sqlite"
rclone copyto catalog-copy.sqlite store:Backups/VK/catalog.sqlite
```

Set `VKBACKUP_CATALOG_REMOTE` to `store:Backups/VK/catalog.sqlite` and give the container a writable
volume at `/data`. It downloads the catalog at every start if the remote one is newer. After an
update, upload it again and restart the container.

## How it works

- The server uses only Python's standard library. The work is reading SQLite, files and rclone pipes,
  which all block, so one thread per connection fits, and there is no web framework to keep up to
  date. The page is plain HTML, CSS and JavaScript without a build step or anything from other sites.
- Lists are paged by position, not by page number, so the start of a long chat opens as fast as its
  end.
- Videos are sent in ranges, which makes seeking work, also through rclone.
- Thumbnails are made on first view and kept in `cache_dir` up to `thumb_cache_mb`.
- Texts from the backup are never treated as HTML, and a strict content security policy blocks
  scripts that are not part of the viewer. HTML, SVG and similar files are only offered as downloads.
- Requests are not logged, because they contain search texts and chat ids.

`/healthz` replies without a login, for monitoring.
