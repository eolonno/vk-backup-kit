# Run it with Docker

One command starts the web app and a worker that imports your archive. You need
[Docker](https://docs.docker.com/get-docker/) with Compose 2.24 or newer.

> **Anyone who can open the site can read your messages and start backups.** There is no login. By
> default only your own computer can open it. Keep it there, in your home network or in a VPN. Do not
> publish it on the internet.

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

If your user id is not 1000 (`id -u` prints it), set `PUID` and `PGID` first, see below. If the ready-made
images are not available, Docker builds them, which takes a few minutes.

## Download the media

The import reads the archive, which has only links to photos, voice messages and files. The worker
contacts VK only for jobs that you start or plan. To download them, use the Backup page of the site, or
the terminal:

```bash
docker compose exec worker vkbackup plan
docker compose exec worker vkbackup fetch --limit 50
docker compose exec -d worker vkbackup fetch
```

The last command runs in the background; `docker compose exec worker vkbackup status` shows how far it
is. The files are in the `backup` folder, and the site shows them after the run. A restart or an update
of the containers ends the download. Start it again, and it continues.

Documents, videos and some photos need your logged-in VK session. Read
[what that means](../README.md#documents-videos-and-older-photos) first. Then put `cookies.txt`
into the `import` folder, set `VKBACKUP_COOKIES=/import/cookies.txt` in `.env`, and run:

```bash
docker compose up -d
docker compose exec worker vkbackup fetch --session
```

`verify`, `metadata`, `organize` and `report` work in the same way. `index` is what the worker does.

A newer archive goes into the same folder, or through **Upload an archive** on the Backup page. The
newest ZIP file is imported, and what you already have stays.

## Settings

Copy `.env.example` to `.env`, change what you need, and run `docker compose up -d` again. The file
explains each setting. The most useful ones:

| Setting | For |
| --- | --- |
| `PUID`, `PGID` | Your user, so that the files belong to you |
| `WEB_BIND`, `WEB_PORT` | Where the site is reachable |
| `VKBACKUP_ENRICHED` | Copies with embedded dates, one folder per chat |
| `VKBACKUP_STORAGE_BACKEND` and the lines below it | Store the files on a server |

Other [environment variables](configuration.md#environment-variables) of `vkbackup` and of the
[web app](web.md#settings) can go into this file as well, except for paths and ports inside the
containers, which `compose.yaml` sets. Put values with `$` or `#` between single quotes. The file can
contain passwords, so keep it private.

## Where the data is

| Place | Content |
| --- | --- |
| `import/` | Your archives; they are only read |
| `backup/` | The downloaded files, and a copy of the catalog |
| volume `worker-state` | The catalog, logs and unfinished downloads |
| volume `published` | The copy of the catalog that the site reads |
| volume `control` | The socket where the worker takes jobs from the site |
| volumes `cache`, `viewer-cache` | Thumbnails |

Back up `backup/`. If the volumes are lost, the worker brings the catalog back from there at the next
start. `docker compose down` keeps the volumes, `docker compose down -v` deletes them.

The copy of the catalog has all your messages. If you do not want them in the storage, set
`VKBACKUP_PUBLISH_UPLOAD=false`, and delete the `catalog` folder in the storage if it is already there:
`backup/catalog/`, or the same folder on your server. A lost state then cannot be restored.

## Use a backup you already have

The containers do not read your old `vkbackup.toml`. Some settings have an
[environment variable](configuration.md#environment-variables). If you changed others, mount your own
config file over `/etc/vkbackup/vkbackup.toml` in the `worker` service. Start from
`deploy/container.toml`, because the paths in it must stay. This matters most for
`index_text = false`: without it, the next import stores the texts of your messages.

Environment variables win over the file. `compose.yaml` sets `VKBACKUP_PUBLISH_UPLOAD`, so change that
one in `.env` and run `docker compose up -d`. After an edit of the config file, run
`docker compose restart worker`: many editors replace the file, and the container would keep the old one.

Do this before the first start:

1. **Files:** set `BACKUP_DIR` to the folder, or configure the rclone remote.
2. **State:** set `STATE_DIR` to the state folder. Otherwise the worker would begin a new, empty catalog.
   Both must start with `/` or `./`. Everything in the state folder will belong to `PUID` and `PGID`, so
   set them first, and check the path.
3. **Name of the storage:** the catalog remembers it, and the container sees another path. Run
   `docker compose run --rm worker status` and set `VKBACKUP_STORAGE_ID` to the name listed under
   "storage". See [the reference](configuration.md#storage).

## Update

```bash
git pull
docker compose pull
docker compose up -d
```

A download that runs in the background ends here. Start it again afterwards.

To build the images yourself, run `docker compose up -d --build`.

## If something is wrong

- `docker compose ps` shows whether both services are running. A healthy worker can still have a problem
  with an archive or the storage.
- `docker compose logs worker` has the reason why an import or a copy failed.
- **"Permission denied":** `PUID` and `PGID` must own the files in the `backup` folder. If you changed
  them later, run `sudo chown -R "$(id -u):$(id -g)" backup`.
- **"Unknown host name":** you open the site under a name with a dot. Add it to
  `VKBACKUP_VIEWER_ALLOWED_HOSTS`.
- **"The login was removed":** delete `VKBACKUP_VIEWER_USER` and `VKBACKUP_VIEWER_PASSWORD` from `.env`, or
  `basic_auth_user` and `basic_auth_password` from your `vkbackup.toml`. Then make sure that only your
  own network can reach the site.

## The small viewer

`docker compose --profile old-viewer up -d` also starts the [viewer](viewer.md) without statistics, on
port 8081. It starts after the first import.
