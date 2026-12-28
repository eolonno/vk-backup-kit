# Configuration reference

The configuration is a TOML file. `vkbackup init` writes a commented example. The file is found in
this order: the `--config` option, the `VKBACKUP_CONFIG` environment variable, `vkbackup.toml` in the
current folder.

Relative paths are resolved against the folder of the config file, and `~` works. Unknown keys are
errors, and every message names the key. `vkbackup doctor` checks the rest.

With Docker, the file is `config/vkbackup.toml`, and the first start creates it. See
[the Docker guide](docker.md#settings).

## See what is in use

`vkbackup config` prints every setting with its value and where that comes from: `default`, `file`, or
the name of the [environment variable](#environment-variables) that replaces it. With `--changed`, it
leaves out the defaults, and `--format json` is for scripts. What may contain a password, such as the
options of plugins, a remote like `nc,pass=...:VK` or a web address, is hidden.

With Docker: `docker compose exec worker vkbackup config --changed`

## Help in your editor

A [JSON Schema](../src/vkbackup/config.schema.json) describes the file. Editors with TOML support by
[Taplo](https://taplo.tamasfe.dev), such as VS Code with the extension Even Better TOML, then
complete keys, show their meaning and mark mistakes. Files from `vkbackup init` are set up for it. In
an older file, add this as the first line:

```toml
#:schema https://raw.githubusercontent.com/eolonno/vk-backup-kit/main/src/vkbackup/config.schema.json
```

A few rules need the tool itself, such as whether a time zone exists or a required option is
missing. `vkbackup doctor` checks them.

## `[export]`

| Key          | Default         | Meaning                                                                           |
| ------------ | --------------- | --------------------------------------------------------------------------------- |
| `path`       | required        | The archive from VK: the ZIP file or an unpacked folder                           |
| `timezone`   | `"UTC+03:00"`   | Time zone of the message times: `UTC+03:00` or a name like `Europe/Berlin`        |
| `owner_name` | from the export | Your name for messages that the export shows as "You"                             |
| `index_text` | `true`          | Keep the message texts in the catalog, for the [viewer](viewer.md) and its search |

If you set `index_text` to `false`, the next `index` removes texts that are already in the catalog,
also those of comments, gifts, photos and wall posts. Your own profile, such as "About me", and the
titles of photos and videos stay.

The export does not say which time zone it uses. `vkbackup doctor --infer-tz` compares a timestamp
inside the pages with the file times in the ZIP and prints the offset. If you change the time zone
later, run `index` and then `metadata` again.

## `[state]`

| Key   | Default   | Meaning                                                 |
| ----- | --------- | ------------------------------------------------------- |
| `dir` | `"state"` | Folder for the catalog, logs, run metrics and the spool |

Keep this folder private. The catalog contains names, chat titles, message texts and signed links.

## `[scope]`

Limits what `plan`, `fetch`, `status` and `report` consider. All conditions must match.

| Key                    | Default    | Meaning                                                                                                          |
| ---------------------- | ---------- | ---------------------------------------------------------------------------------------------------------------- |
| `chat_kinds`           | all        | Any of `dm`, `self` (Saved Messages), `group`, `community`                                                       |
| `include_chats`        | `[]` (all) | Chat ids (numbers) or title patterns (strings, `*` and `?` work)                                                 |
| `exclude_chats`        | `[]`       | The same, but skips the chats                                                                                    |
| `attachment_types`     | `[]` (all) | `photo`, `video`, `doc`, `voice`, `audio`, `sticker`, `wall`, `link`, `forward`, `call`, `gift`, `poll`, `other` |
| `own_uploads_only`     | `false`    | Only attachments from messages you sent                                                                          |
| `date_from`, `date_to` | none       | Dates such as `2020-01-31`, both inclusive                                                                       |

The pictures of gifts, albums and your profile count as `photo` and belong to no chat. `plan` and
`fetch` leave them out if `chat_kinds`, `include_chats`, `own_uploads_only` or `--chats` limits the
chats.

`vkbackup report` lists the ids of all chats with `--format json`.

## `[fetch]`

There is always only one request at a time. Times are in seconds.

| Key                   | Default              | Meaning                                                            |
| --------------------- | -------------------- | ------------------------------------------------------------------ |
| `interval_s`          | `1.0`                | Pause between requests                                             |
| `jitter_s`            | `1.0`                | Extra random pause, from 0 up to this value                        |
| `per_host_interval_s` | `3.0`                | Pause between requests to the same host                            |
| `max_attempts`        | `4`                  | Attempts per file within a run                                     |
| `base_backoff_s`      | `10.0`               | First pause after an error; doubles with every attempt             |
| `max_backoff_s`       | `300.0`              | Longest pause after an error                                       |
| `max_retry_after_s`   | `900.0`              | If the server asks to wait longer than this, the run pauses        |
| `breaker_throttles`   | `3`                  | Pause the run after this many "too many requests" replies in a row |
| `breaker_errors`      | `15`                 | The same for server and connection errors                          |
| `breaker_denied`      | `15`                 | The same for "access denied" replies                               |
| `timeout_s`           | `30.0`               | Network timeout                                                    |
| `max_file_mb`         | `0`                  | Skip larger files; `0` means no limit                              |
| `user_agent`          | identifies this tool | User agent of requests without a login                             |

### `[fetch.session]`

Used by `fetch --session` only.

| Key            | Default           | Meaning                                                                                          |
| -------------- | ----------------- | ------------------------------------------------------------------------------------------------ |
| `cookies_file` | none              | Cookies in Netscape format (`cookies.txt`)                                                       |
| `browser`      | none              | Read cookies from this browser instead, such as `firefox` or `chrome`; needs the `browser` extra |
| `profile`      | default profile   | Browser profile name or path                                                                     |
| `interval_s`   | `5.0`             | Pause between requests with your session                                                         |
| `jitter_s`     | `5.0`             | Extra random pause                                                                               |
| `user_agent`   | a Firefox version | Best set to the user agent of the browser the cookies come from                                  |

The other `[fetch]` limits apply to the session as well.

## `[storage]`

| Key        | Default                                           | Meaning                                                   |
| ---------- | ------------------------------------------------- | --------------------------------------------------------- |
| `backend`  | `"local"`                                         | `local`, `rclone` or the name of a [plugin](extending.md) |
| `id`       | made from the target, such as `local:/srv/backup` | Name of this storage in the catalog, see below            |
| `layout`   | `"objects/sha256/{sha2}/{sha256}.{ext}"`          | Path of originals; must contain `{sha256}`                |
| `spool_mb` | `200`                                             | Upload whenever this much has been downloaded             |
| `options`  |                                                   | Table with the options of the backend, see below          |

Variables for `layout`: `{sha256}`, `{sha2}` (first two characters), `{sha8}` (first eight), `{ext}`.
Choose the layout before the first run: files that are already stored are not moved.

The catalog remembers in which storage a file is. If the same backup gets another path or another
remote name, for example in a container, set `id` to the name that is recorded. `vkbackup status`
lists the names. Without that, `fetch`, `metadata`, `organize` and `verify --requeue` stop instead of
storing everything a second time. If you copied the files to a new place, run `vkbackup verify` there
once instead: it reads all of them and records the new storage. If you want to begin a new, empty
backup, use another `state.dir`.

With an `id`, `vkbackup` trusts you that this is the same storage. Run `vkbackup verify` once after you
set it. Do not use `verify --requeue` before that: with a wrong path, all files would count as lost and
be fetched again.

If a storage lost its files, run `vkbackup verify`, `vkbackup verify --requeue` and `vkbackup fetch`, in
this order. If they stop because the storage is not known, set `id` to its name in the list first.

The options inside a remote name such as `nc,pass=...:VK`, and the path after them, are not shown,
because they can hold a password. Put them into the rclone configuration instead. A hidden name cannot
be copied from the list: `id` must then be `rclone:` and the whole old remote, with a `/` at the end if
it has a path.

### Options for `local`

| Option | Default  | Meaning                             |
| ------ | -------- | ----------------------------------- |
| `path` | required | Target folder; created if necessary |

### Options for `rclone`

| Option               | Default          | Meaning                                                                                                            |
| -------------------- | ---------------- | ------------------------------------------------------------------------------------------------------------------ |
| `remote`             | required         | Remote and folder, such as `myremote:Backups/VK`                                                                   |
| `config`             | rclone's default | Path of the rclone config file                                                                                     |
| `binary`             | `"rclone"`       | Name or path of the program                                                                                        |
| `extra_args`         | `[]`             | More arguments for every call, such as `["--bwlimit", "2M"]`                                                       |
| `transfers`          | `4`              | Parallel uploads of small files; large files go one at a time                                                      |
| `verify_server_copy` | `"hash"`         | How to check copies made on the server. `"hash"` downloads the copy to compare it; `"size"` compares only the size |

Uploads are always verified by reading them back. `verify_server_copy` only concerns enriched files
that the server copies between folders.

## `[metadata]`

| Key        | Default | Meaning                                  |
| ---------- | ------- | ---------------------------------------- |
| `sidecars` | `true`  | Write `<file>.xmp` next to each original |

## `[enriched]`

Enriched files are copies with the date and a description embedded. Originals are never changed.

| Key        | Default                         | Meaning                                                                    |
| ---------- | ------------------------------- | -------------------------------------------------------------------------- |
| `enabled`  | `false`                         | Create enriched copies                                                     |
| `backend`  | same as `[storage]`             | Store them in a different backend                                          |
| `id`       | made from the target            | Like `storage.id`, for that backend                                        |
| `options`  |                                 | Options for that backend; only used together with `backend`                |
| `prefix`   | `"enriched"`                    | Folder for all enriched copies                                             |
| `template` | `"{chat_group}/{sha256}.{ext}"` | Path below the prefix                                                      |
| `kinds`    | `["photo", "video"]`            | What to copy. Built in: JPEG photos and mp4, mov, m4v, webm and mkv videos |
| `max_mb`   | `2048`                          | Skip larger files; `0` means no limit                                      |

Variables for `template`:

| Variable                       | Example                    | Meaning                                                                   |
| ------------------------------ | -------------------------- | ------------------------------------------------------------------------- |
| `{chat_group}`                 | `Hiking club`              | Title of a group or community; `DMs and Saved Messages` for private chats |
| `{chat_title}`                 | `Alice Example`            | Title of any chat                                                         |
| `{chat_kind}`                  | `dm`                       | `dm`, `self`, `group` or `community`                                      |
| `{chat_id}`                    | `2000000001`               | Id of the chat                                                            |
| `{year}`, `{month}`, `{date}`  | `2019`, `03`, `2019-03-04` | When the message was sent; `unknown` if there is no date                  |
| `{sender_name}`                | `Alice Example`            | Who sent it                                                               |
| `{msg_id}`, `{ord}`            | `1234`, `0`                | Message id and position within the message                                |
| `{sha256}`, `{sha2}`, `{sha8}` |                            | Hash of the original, or its first characters                             |
| `{ext}`                        | `jpg`                      | Extension; the template must end with `.{ext}`                            |

Rules:

- Characters that are not allowed in file names become `_`, and long names are shortened.
- Chats with the same title get their id added: `Team (2000000001)`.
- A file posted in several chats gets one copy per chat, placed by its first message there.
- If two files would get the same path, one of them gets its hash added.
- After changing the template or prefix, run `vkbackup organize`. It moves and copies, but never
  deletes. If you change the prefix, the copies below the old one stay, and `metadata` creates new
  ones.
- `organize` stops if it cannot read a folder below the prefix. If the copies have a disk of their
  own, keep a prefix, because `lost+found` at the top of a disk is often closed.

An enriched video needs free space for a temporary copy in the state folder, twice the size of the
file if the storage is remote.

## `[viewer]`

Used by `vkbackup serve`, see [the viewer](viewer.md). The [web app](web.md#settings) uses `cache_dir`,
`thumb_cache_mb`, `prefer_enriched`, `timezone` and `allowed_hosts`.

| Key               | Default                | Meaning                                                                                                                                     |
| ----------------- | ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `host`            | `"127.0.0.1"`          | Address to listen on; `0.0.0.0` makes the viewer reachable from your network                                                                |
| `port`            | `8080`                 | Port; `0` picks a free one                                                                                                                  |
| `cache_dir`       | `<state>/viewer-cache` | Folder for thumbnails; can be deleted at any time. Default of the web app: a temporary folder                                               |
| `thumb_cache_mb`  | `500`                  | Size limit of that folder; the least recently used thumbnails go first                                                                      |
| `page_size`       | `50`                   | Messages per request, at most 200                                                                                                           |
| `prefer_enriched` | `true`                 | Show the enriched copy of a file if there is one                                                                                            |
| `timezone`        | `export.timezone`      | Time zone for display                                                                                                                       |
| `allowed_hosts`   | `[]`                   | Names under which the viewer is opened, such as `["vk.example.org"]`. Only IP addresses, names without a dot and `localhost` work otherwise |

## `[publish]`

The catalog in the state folder is written while a command runs. Other programs, such as the
[web app](web.md), are better off with a finished copy.

| Key           | Default                    | Meaning                                                                                    |
| ------------- | -------------------------- | ------------------------------------------------------------------------------------------ |
| `path`        | none                       | File for the copy. It is replaced in one step after every command that changes the catalog |
| `upload`      | `false`                    | Also keep a copy in the storage                                                            |
| `remote_path` | `"catalog/catalog.sqlite"` | Path of that copy in the storage                                                           |

The first import is published when it is complete. `vkbackup publish` makes the copies at any other
time.

If you lose the state folder, `vkbackup restore-catalog` brings the catalog back from the storage into
an empty one. A catalog in the storage is only replaced by a later state of itself. Any other one, for
example from a second computer, is left alone, and the command reports an error. Do not run two
computers with the same `remote_path` at the same time.

If the structure of the catalog is damaged, for example by a failing disk, it is not copied: the command
reports it, and both copies stay as they are. Single changed characters cannot be noticed.

The copy has the same private data as the catalog: messages, names and links.

## `[worker]`

`vkbackup worker` is a service for containers. It watches a folder and imports every new archive that
appears there, publishes the catalog, and restores it from the storage if the state folder is empty
and `publish.upload` is on. It needs `publish.path`. It makes a request to VK
only for a job that you start or plan.

| Key             | Default | Meaning                                                                                                      |
| --------------- | ------- | ------------------------------------------------------------------------------------------------------------ |
| `import_dir`    | none    | Folder to watch. Of several ZIP files, the newest is used. One that is older than the last import is ignored |
| `status_file`   | none    | What the worker is doing, as JSON for the web app. It has no names or paths                                  |
| `socket`        | none    | Unix socket where other programs can start and stop jobs, see below                                          |
| `poll_s`        | `5.0`   | Seconds between two looks at the folder, from 1 to 86400                                                     |
| `settle_s`      | `30.0`  | An archive must be unchanged for this long before it is imported                                             |
| `max_upload_mb` | `10000` | Largest archive that can be uploaded through the socket                                                      |

You can run other commands next to it. The worker waits until they are finished. It uses changes in the
config file without a restart, except for `state.dir`, `worker.socket` and `[logging]`.

With `socket`, the worker accepts HTTP requests on a Unix socket that only its own user can open. It
is meant for the web app. There are five jobs: `import`, `fetch`, `retry`, `verify` and `metadata`.
`fetch` and `retry` download from VK with your `[fetch]` limits, but never with your VK session. No
job deletes files. Only one job runs at a time, and a stopped one keeps what is done so far.

```sh
curl --unix-socket worker.sock http://worker/status
curl --unix-socket worker.sock http://worker/runs
curl --unix-socket worker.sock http://worker/plan --json '{"action": "fetch", "kinds": ["photo"]}'
curl --unix-socket worker.sock http://worker/jobs --json '{"action": "fetch", "kinds": ["photo"]}'
curl --unix-socket worker.sock http://worker/stop -X POST
curl --unix-socket worker.sock http://worker/schedule --json '{"retry": {"every": "week", "on": 1, "time": "03:00"}}'
curl --unix-socket worker.sock http://worker/upload -T Archive.zip -X POST -H 'Content-Type: application/zip'
```

`/upload` puts an archive into `import_dir` under a new name, and it is imported like any other. One
upload is possible at a time. Status 409 has one of these errors: `busy`, `not_zip`, `no_space` or
`not_writable`. An upload that is cut off, or gets no data for a minute, leaves nothing behind.

An upload counts as new from the moment it is sent. If you upload an older archive after a newer one,
old names of chats can come back; no messages are lost. Do not let two workers use the same folder.

`/stop` ends the running job. With `{"id": 1}`, the number from `/status`, it ends only that job and
otherwise answers `no_job`.

`kinds` and `chats` are possible for `fetch` and `retry`: the names that `vkbackup fetch --help` lists,
and the numbers of up to 2000 chats. They only narrow what `[scope]` allows. Leave `chats` out for
all of them; an empty list is refused. `/plan` answers with the number of `files` to request and about
how many `seconds` the pauses between them take, and asks VK for nothing. If a job or a plan
is not possible now, the answer has status 409 and one of these errors: `busy`, `no_catalog`,
`import_unfinished` (run `import` first; if the archive is damaged, add a good one), `no_job` or
`plan_failed` (the log of the worker has the kind of error). After
you stop an import, the archives that are in the folder at that moment wait until the next `import` job
or a restart of the worker. Later ones are imported as usual.

`/schedule` plans the jobs `retry` and `verify`. Nothing is planned unless you do it. `every` is `day`,
`week` with `on` from 1 (Monday) to 7, or `month` with `on` from 1 to 28; `time` is in
`viewer.timezone`. A request replaces all rules, and `{}` removes them. Without a body (GET) it answers
with the rules, the `next` times and a `version`. Send `{"schedule": rules, "version": "..."}` to change
them only if nobody else did meanwhile; otherwise the error is `changed`. The others are `not_saved`,
`read_only` (the settings file cannot be written) and `bad_settings` (it has a mistake).

`/settings` answers with every setting, its source and whether it is `editable`, the `text` of the
settings file, a `version`, and whether the file is `writable`, as far as the worker can tell. Send
`{"version": "...", "values": {"fetch.interval_s": 2}}` to change single settings, where `null` brings
back the default, or `{"version": "...", "text": "..."}` for the whole file. Whoever can open the web
app can do this, so storage, paths, programs, templates, the browser and cookies of the VK session,
`export.index_text`, `[worker]` and the address and names of the viewer can only be changed in the file
itself. Such a request gets status 422 with `protected` and the key. The other errors with this status
are `locked` (a variable sets it) and `invalid` with the reason, for example a pause that is too short:
VK could block you, so the web app has limits that the file does not have. Status 409 has the same
errors as `/schedule`. After a restart of the worker, an old `version` gets `changed` too.

Lines that may contain a password are shown as `#:hidden 1`, also every comment with `=` or `"` that you
wrote yourself. Leave these lines as they are, and they come back when you save. A password in a comment
without such a sign cannot be recognised, so do not write one there. The same goes for the middle lines
of a text in `"""` that you turned off with `#`. `text` is `null` if it is not certain that all of them
were found, for example with a comment behind the name of a section that looks like a password. It is
also `null` if the file has more than 150,000 characters, a line has more than 2,000 characters or 200
dots, or a list is very long. Comments inside a list are lost when `values` replaces that list.

A planned job waits until the running one has ended. If the worker was off at that time, or for several
of them, the job runs once after the start. If the worker is stopped during a planned job, `retry`
goes on at its next time, and `verify` begins again then. A planned job goes before a new archive,
which is imported afterwards. The rules are in [`[schedule]`](#schedule) and need `worker.socket`.

`retry` downloads from VK everything that is not stored yet, with your `[fetch]` limits. Each time it
also asks again for links that failed for good. `verify` reads every stored file, so with a remote
storage it downloads all of them.

A damaged archive is reported and left alone until you replace it. Chats that could be read before the
damaged page are kept, and an older archive only adds to them. An archive with a date in the future is
imported after all others. Other problems, such as a storage that is offline, are tried again after 30
seconds, and then with pauses of up to an hour.

## `[schedule]`

Jobs that `vkbackup worker` starts by itself. Nothing is planned by default. The Backup page of the web
app changes this section too. Your comments stay, except for those in the table of a job that you turn
off, and the version before is kept next to the file as `vkbackup.toml.previous`.

```toml
[schedule.retry]
every = "week"
on = 1
time = "03:00"
```

| Key               | Meaning                                                                          |
| ----------------- | -------------------------------------------------------------------------------- |
| `retry`, `verify` | One table for each job, see [above](#worker)                                     |
| `every`           | `day`, `week` or `month`                                                         |
| `on`              | With `week` from 1 (Monday) to 7, with `month` from 1 to 28. Not used with `day` |
| `time`            | Such as `03:00`, in `viewer.timezone`                                            |

Older versions kept the rules in the state folder. The worker moves them here at its next start. If it
cannot write the file, they stay there, and rules in the file win. If you add rules to the file and delete
them again before the worker has read it, for example while it is stopped, older ones in the state folder
count again.

An older version refuses a file with `[schedule]`, so remove the section before you go back to one.

## `[logging]`

| Key              | Default                     | Meaning                                                       |
| ---------------- | --------------------------- | ------------------------------------------------------------- |
| `level`          | `"INFO"`                    | Console level: `DEBUG`, `INFO`, `WARNING` or `ERROR`          |
| `console`        | `"human"`                   | `human` (uses `rich` if installed), `plain` or `json`         |
| `json_file`      | `<state>/logs/events.jsonl` | Log with one JSON object per line                             |
| `metrics_file`   | none                        | Also write the metrics of the latest run here, for monitoring |
| `progress_every` | `50`                        | Items between two progress lines                              |

URLs are reduced to their host, and cookies and tokens are removed, before anything is logged.
Metrics of every run are in `<state>/runs/<run id>.json`.

## Environment variables

They take precedence over the file.

| Variable                                       | Replaces                                                                                     |
| ---------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `VKBACKUP_CONFIG`                              | the location of the config file                                                              |
| `VKBACKUP_EXPORT`                              | `export.path`                                                                                |
| `VKBACKUP_TIMEZONE`                            | `export.timezone`                                                                            |
| `VKBACKUP_STATE_DIR`                           | `state.dir`                                                                                  |
| `VKBACKUP_COOKIES`                             | `fetch.session.cookies_file`                                                                 |
| `VKBACKUP_LOG_LEVEL`                           | `logging.level`                                                                              |
| `VKBACKUP_RCLONE_CONFIG`                       | the `config` option of rclone backends                                                       |
| `VKBACKUP_STORAGE_BACKEND`                     | `storage.backend`; if it differs, `storage.options` and `storage.id` of the file are ignored |
| `VKBACKUP_STORAGE_ID`                          | `storage.id`                                                                                 |
| `VKBACKUP_STORAGE_PATH`                        | the `path` option, if the storage backend is `local`                                         |
| `VKBACKUP_RCLONE_REMOTE`                       | the `remote` option, if the storage backend is `rclone`                                      |
| `VKBACKUP_ENRICHED`                            | `enriched.enabled`                                                                           |
| `VKBACKUP_PUBLISH_PATH`                        | `publish.path`                                                                               |
| `VKBACKUP_PUBLISH_UPLOAD`                      | `publish.upload`                                                                             |
| `VKBACKUP_PUBLISH_REMOTE_PATH`                 | `publish.remote_path`                                                                        |
| `VKBACKUP_IMPORT_DIR`                          | `worker.import_dir`                                                                          |
| `VKBACKUP_STATUS_FILE`                         | `worker.status_file`                                                                         |
| `VKBACKUP_WORKER_SOCKET`                       | `worker.socket`                                                                              |
| `VKBACKUP_WORKER_MAX_UPLOAD_MB`                | `worker.max_upload_mb`                                                                       |
| `VKBACKUP_VIEWER_HOST`, `VKBACKUP_VIEWER_PORT` | `viewer.host`, `viewer.port`                                                                 |
| `VKBACKUP_VIEWER_CACHE_DIR`                    | `viewer.cache_dir`                                                                           |
| `VKBACKUP_VIEWER_THUMB_CACHE_MB`               | `viewer.thumb_cache_mb`                                                                      |
| `VKBACKUP_VIEWER_PAGE_SIZE`                    | `viewer.page_size`                                                                           |
| `VKBACKUP_VIEWER_PREFER_ENRICHED`              | `viewer.prefer_enriched`                                                                     |
| `VKBACKUP_VIEWER_TIMEZONE`                     | `viewer.timezone`                                                                            |
| `VKBACKUP_VIEWER_ALLOWED_HOSTS`                | `viewer.allowed_hosts`, separated by commas                                                  |
