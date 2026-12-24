# Run it with Docker

One command starts the web app and a worker that imports your archive. You need
[Docker](https://docs.docker.com/get-docker/) with Compose 2.24 or newer.

> **Anyone who can open the site can read your messages.** By default only your own computer can. Keep
> it there, in your home network or in a VPN. Do not publish it on the internet.

## Start

```bash
git clone https://github.com/eolonno/vk-backup-kit
cd vk-backup-kit
docker compose up -d
```

1. Open <http://127.0.0.1:8080/>. A setup page tells you what to do.
2. Copy the ZIP file from VK into the `import` folder. Do not unpack it.
3. Wait. The page shows the progress and opens your chats when the import is finished. A million messages
   take a few minutes.

If your user id is not 1000 (`id -u` prints it), set `PUID` and `PGID` first, see below.

## Download the media

The import reads the archive, which has only links to photos, voice messages and files. The worker never
contacts VK by itself. To download them:

```bash
docker compose exec worker vkbackup plan
docker compose exec worker vkbackup fetch --limit 50
docker compose exec -d worker vkbackup fetch
```

The last command runs in the background; `docker compose exec worker vkbackup status` shows how far it
is. The files are in the `backup` folder. The site shows the new ones after the run. All other commands work in
the same way.

A newer archive goes into the same folder. The newest ZIP file is imported, and what you already have
stays.

## Settings

Copy `.env.example` to `.env`, change what you need, and run `docker compose up -d` again. The file
explains each setting. The most useful ones:

| Setting | For |
| --- | --- |
| `PUID`, `PGID` | Your user, so that the files belong to you |
| `WEB_BIND`, `WEB_PORT` | Where the site is reachable |
| `VKBACKUP_VIEWER_USER`, `VKBACKUP_VIEWER_PASSWORD` | A login |
| `VKBACKUP_ENRICHED` | Copies with embedded dates, one folder per chat |
| `VKBACKUP_STORAGE_BACKEND` and the lines below it | Store the files on a server |

Every [environment variable](configuration.md#environment-variables) of `vkbackup` and of the
[web app](web.md#settings) can go into this file. It can contain passwords, so keep it private.

## Where the data is

| Place | Content |
| --- | --- |
| `import/` | Your archives; they are only read |
| `backup/` | The downloaded files, and a copy of the catalog |
| volume `state` | The catalog, logs and unfinished downloads |
| volume `published` | The copy of the catalog that the site reads |
| volumes `cache`, `viewer-cache` | Thumbnails |

Back up `backup/`. If the volumes are lost, the worker brings the catalog back from there at the next
start. `docker compose down` keeps the volumes, `docker compose down -v` deletes them.

The copy of the catalog has all your messages. If you do not want them in the storage, set
`VKBACKUP_PUBLISH_UPLOAD=false`.

## Use a backup you already have

- **Files:** set `BACKUP_DIR` to the folder, or configure the rclone remote.
- **State:** set `STATE_DIR` to the state folder. Otherwise the worker would begin a new, empty catalog.
- **Name of the storage:** it is recorded in the catalog, and the container sees another path. Run
  `docker compose exec worker vkbackup status` and set `VKBACKUP_STORAGE_ID` to the name listed under
  "storage". See [the reference](configuration.md#storage).

## Update

```bash
git pull
docker compose pull
docker compose up -d
```

To build the images yourself, run `docker compose up -d --build`.

## If something is wrong

- `docker compose ps` shows whether both services are healthy.
- `docker compose logs worker` has the reason why an import failed.
- **"Permission denied":** `PUID` and `PGID` must be the owner of the folders.
- **"Unknown host name":** you open the site under a name with a dot. Add it to
  `VKBACKUP_VIEWER_ALLOWED_HOSTS`, or set a login.

## The small viewer

`docker compose --profile old-viewer up -d` also starts the [viewer](viewer.md) without statistics, on
port 8081.
