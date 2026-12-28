# vk-backup-kit

[![CI](https://github.com/eolonno/vk-backup-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/eolonno/vk-backup-kit/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

VK (vk.com) lets you download an archive of your data, but the archive contains only *links* to
the photos, voice messages, documents and videos in your chats. `vkbackup` downloads those files,
checks them, and stores them where you want: a local disk, or any of the services that
[rclone](https://rclone.org) supports (WebDAV, S3, SFTP, Google Drive and more).

- **Polite.** One request at a time with pauses, backoff and a circuit breaker that pauses the run
  when VK pushes back.
- **Resumable.** Progress is kept in a SQLite catalog. Stop at any time and run the command again.
- **Verified.** Every stored file is read back and its SHA-256 compared before it counts as done.
- **Deduplicated.** A picture posted in five chats is stored once.
- **Context is kept.** Optional XMP sidecars record the chat, sender, message and time.
- **Browsable.** Optional copies with embedded dates, in folders you define with a template.
- **Readable.** A web viewer shows the chats with their media and searches all messages.
- **Extensible.** Storage backends, downloaders and enrichers can be added as plugins.

**[Try the web app](https://eolonno.github.io/vk-backup-kit/)** with two years of made-up messages. It runs
in your browser.

## Use it responsibly

This tool is for backing up **your own data** from **your own account**. Other people appear in your
chats: treat the result as private. Follow the VK terms of service. The default pace is slow on
purpose; lowering it can get your IP address or account blocked. The tool never solves captchas or
works around access restrictions. It is not affiliated with VK.

## Quick start with Docker

```bash
git clone https://github.com/eolonno/vk-backup-kit
cd vk-backup-kit
docker compose up -d
```

Open <http://127.0.0.1:8080/> and follow the setup page: request your archive from VK, put the ZIP file
into the `import` folder, and your chats appear. [The Docker guide](docs/docker.md) explains how to
download the media, store it on a server and open the site in your home network.

## Quick start without Docker

You need Python 3.11 or newer on Linux or macOS. [FFmpeg](https://ffmpeg.org) is recommended for
videos.

1. Request your archive at <https://vk.com/data_protection?section=rules&scroll_to_archive=1>.
   Include messages. VK tells you when it is ready to download.
2. Install the tool:

   ```bash
   git clone https://github.com/eolonno/vk-backup-kit
   cd vk-backup-kit
   python3 -m venv .venv && source .venv/bin/activate
   pip install '.[video]'
   ```

3. Create a config and edit the export path and the target folder:

   ```bash
   vkbackup init          # writes vkbackup.toml
   vkbackup doctor        # checks the config, export, tools and storage
   ```

4. Run it:

   ```bash
   vkbackup index         # reads the export into the catalog
   vkbackup plan          # shows what would be fetched, without any request
   vkbackup fetch --limit 50
   vkbackup fetch         # everything else; stop and repeat as you like
   vkbackup report
   ```

### Store on a server with rclone

Create a remote with `rclone config`, then set the backend:

```toml
[storage]
backend = "rclone"

[storage.options]
remote = "myremote:Backups/VK"
```

Files pass through a small local spool (200 MB by default), so the archive never has to fit on your
disk. See [examples/rclone-webdav.toml](examples/rclone-webdav.toml).

### Documents, videos and older photos

These have no direct link in the archive and need your logged-in VK session. Either export the
cookies of vk.com and vk.ru to a `cookies.txt` file, or let the tool read them from your browser:

```toml
[fetch.session]
browser = "firefox"
```

```bash
vkbackup fetch --session
```

**Run this from the same public IP address as that browser.** VK ties a session to the IP address of
the login. Treat `cookies.txt` like a password.

## Browse the backup

```bash
vkbackup serve         # http://127.0.0.1:8080/
```

The viewer shows your chats with photos, voice messages and videos in place, and searches all
messages. It never changes anything. It is meant for your own computer or home network, not for the
open internet. All options are in [the viewer guide](docs/viewer.md).

There is also a larger [web app](docs/web.md) with statistics, a gallery and a dark theme. It is what
the Docker setup starts.

## Commands

| Command | What it does |
| --- | --- |
| `init` | Writes a commented example config |
| `doctor` | Checks config, export, tools, storage and session; `--infer-tz` guesses the time zone |
| `index` | Reads the export into the catalog; repeat it with a newer export to refresh the links |
| `plan` | Shows what `fetch` would do, without any request |
| `fetch` | Downloads, stores and verifies |
| `status` | Progress by chat kind, type and status |
| `metadata` | Creates or updates sidecars and enriched copies |
| `organize` | Moves enriched copies after you change the folder template; `--dry-run` shows the plan |
| `verify` | Reads all stored originals again and compares hashes |
| `serve` | Shows the backup in a web browser, read-only |
| `publish`, `restore-catalog` | Copy the catalog for the web app and into the storage, and bring it back |
| `worker` | Imports archives from a folder as they arrive; used by the containers |
| `report` | Summary per chat as a table, JSON or CSV |

| Exit code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Error |
| 2 | Paused for safety, or interrupted. Run the same command again later to resume |
| 3 | Configuration or usage error |
| 4 | The VK export is damaged or the wrong one |

## What you get

```text
backup/
├── objects/sha256/ab/ab12….jpg         original, never modified
├── objects/sha256/ab/ab12….jpg.xmp     sidecar: chat, sender, message, time
└── enriched/                           optional copies for browsing
    ├── DMs and Saved Messages/ab12….jpg
    └── Hiking club/cd34….mp4
```

Both layouts are templates. For example, `{chat_title}/{year}/{date}_{sha8}.{ext}` sorts the
enriched copies by chat and year. All settings are in the
[configuration reference](docs/configuration.md).

## Limitations

- **Forwarded messages** are only counted in the archive ("2 attached messages"). Their contents are
  not in it, so they cannot be backed up.
- **Deleted files, private albums and restricted videos** cannot be recovered. They are listed with
  the reason.
- **Dates** are the time a message was sent, because VK removes camera metadata from photos. Files
  sent as documents often keep their own date, which is then used. Sidecars say which one it is.
- **Videos embedded from other sites**, such as YouTube, are recorded but not downloaded.
- **VK changes.** Page formats are not documented and can change at any time.
- **Windows** is not tested.

## More

- [Docker guide](docs/docker.md)
- [Configuration reference](docs/configuration.md)
- [The viewer](docs/viewer.md) and [the web app](docs/web.md)
- [Architecture](docs/architecture.md)
- [Writing plugins](docs/extending.md)
- [FAQ and troubleshooting](docs/faq.md)
- [Contributing](CONTRIBUTING.md) and [security policy](SECURITY.md)

Licensed under the [MIT License](LICENSE).
