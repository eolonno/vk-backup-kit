# Architecture

```mermaid
flowchart LR
    export[(VK export)] -->|index| catalog[(SQLite catalog)]
    catalog -->|queue| fetcher[Fetch loop]
    fetcher --> resolvers{Resolver}
    resolvers --> direct[Direct links]
    resolvers --> pages[Photo and document pages]
    resolvers --> video[Videos, yt-dlp]
    direct & pages & video --> client[Polite HTTP]
    fetcher --> spool[(Local spool)]
    spool -->|put, read back, compare| storage[(Storage backend)]
    storage --> derive[Sidecars and enriched copies]
    catalog --> derive
    catalog & storage --> viewer[Web viewer]
    derive --> storage
```

## Modules

| Module | Responsibility |
| --- | --- |
| `cli` | Arguments, exit codes, run records, locking |
| `config` | TOML to frozen dataclasses, validation |
| `export` | Parsing the export; classifying links |
| `catalog` | Schema, migrations and all SQL except the queries of the viewer |
| `throttle` | Pacing, retries, circuit breaker |
| `session` | Cookies and the login check |
| `resolvers/` | From an attachment reference to a file or a reason |
| `fetcher` | The loop around resolvers, spool and storage |
| `storage/` | Backends |
| `metadata`, `enrichers` | XMP, EXIF, container tags |
| `layout` | Templates, sanitizing, planning; pure functions |
| `derive` | Keeps sidecars, enriched copies and their layout up to date |
| `publish` | Finished copies of the catalog, and restoring one |
| `worker` | The service for containers: imports, status file. Runs the normal commands as processes |
| `locking`, `progress` | One command at a time per state folder, and how far it is |
| `viewer/` | Read-only web viewer: `queries` for the catalog, `media` for files, `server` for HTTP |
| `logs` | Handlers and redaction |

## Life of an attachment

1. `index` stores the reference with a *category* (`photo`, `doc`, …) and a *URL kind*:
   `direct`, `vk_photo`, `vk_doc`, `vk_video`, `vk_page`, `external` or `none`.
2. `fetch` settles everything that needs no request. For the rest it asks the first matching
   resolver.
3. A download is validated, hashed and moved to the spool. Its status is `spooled`.
4. When the spool is full, or the run ends, the files are uploaded and read back. Only a matching
   hash turns the status into `verified`, and only then is the local copy removed.

| Status | Meaning | Tried again by |
| --- | --- | --- |
| `verified` | Stored and checked | |
| `spooled` | Downloaded, upload not confirmed | the next `fetch` uploads it |
| `retryable` | Temporary error | the next `fetch` |
| `auth_required` | Needs a login | `fetch --session` |
| `not_found_or_denied` | Deleted or not accessible | `--retry-failed` |
| `external` | Hosted outside VK | `--retry-failed` |
| `unsupported` | A page without a file we can get | `--retry-failed` |
| `not_a_file` | The reply was empty, damaged or an error page | `--retry-failed` |
| `excluded` | Larger than `fetch.max_file_mb` | `--retry-failed` |
| `placeholder` | The export has no link | `--retry-failed` |

## Decisions

**One request at a time.** Speed is not worth a blocked account. All requests share one global pace
plus one per host. Repeated throttling, a captcha or a login page ends the run with exit code 2.

**Known-bad items go last.** Otherwise a resumed run would begin with the same failing links and trip
the circuit breaker at once.

**Content addressing.** Files are named by their hash, so repeated posts are stored once and a file
can be checked without the catalog.

**Verification lives in the base class.** `StorageBackend.put`, `copy` and `move` read back and
compare on top of a few primitives, so plugins get this for free. There is no public delete: only the
source of a verified move is ever removed.

**Bounded local space.** Media goes through the spool. Large files are streamed one at a time.
`rclone rcat` always gets `--size`, because without it rclone may first collect the whole stream in a
temporary folder, which is often in memory.

**Derived files are disposable.** Sidecars and enriched copies have a digest of their input in the
catalog. If the digest is unchanged, they are skipped. Deleted copies are noticed by `organize` and
recreated by `metadata`.

**Honest dates.** The time of a message is not the time a photo was taken. Metadata says where the
date comes from, and existing EXIF or XMP in a file is never replaced.

**Redaction at the handler.** The filter is attached to the log handlers, so it also covers plugins
and tracebacks. Signed VK links carry secrets in the path as well, so only the host is kept.
