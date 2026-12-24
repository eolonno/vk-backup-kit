# Writing plugins

Plugins are normal Python packages that announce their classes through entry points. Three groups
exist:

| Group | Base class | Purpose |
| --- | --- | --- |
| `vkbackup.storage` | `vkbackup.storage.StorageBackend` | Where files go |
| `vkbackup.resolvers` | `vkbackup.resolvers.Resolver` | How an attachment is downloaded |
| `vkbackup.enrichers` | `vkbackup.enrichers.Enricher` | How metadata is embedded in a copy |

Before version 1.0 these interfaces may change in minor releases; see the changelog.
[tests/test_plugins.py](../tests/test_plugins.py) has a complete minimal plugin of each type.

## Registering

```toml
# pyproject.toml of your package
[project]
name = "vkbackup-memory"
version = "0.1.0"
dependencies = ["vk-backup-kit"]

[project.entry-points."vkbackup.storage"]
memory = "vkbackup_memory:MemoryBackend"
```

Install the package in the same environment. `vkbackup doctor` lists the plugins it finds. Plugins run
with your permissions and can see your data, so install only what you trust.

## A storage backend

Implement the primitives. `put`, `copy`, `move`, `sha256` and `put_tree` come from the base class,
including the read-back check.

```python
import io

from vkbackup.errors import StorageError
from vkbackup.storage import FileStat, StorageBackend


class MemoryBackend(StorageBackend):
    name = "memory"

    def __init__(self, label):
        self.label, self.files = label, {}

    @classmethod
    def from_options(cls, options):
        # Reads [storage.options]. Unknown options are rejected automatically.
        return cls(options.string("label", "default"))

    @property
    def identity(self):
        # The name in the catalog, unless storage.id is set. Stable, and without secrets.
        return f"memory:{self.label}"

    def _write(self, local, rel):
        self.files[rel] = local.read_bytes()

    def put_stream(self, stream, rel, size):
        self.files[rel] = stream.read()  # a real backend should not buffer everything

    def stat(self, rel):
        return FileStat(rel, len(self.files[rel])) if rel in self.files else None

    def list(self, prefix=""):
        for rel, data in self.files.items():
            if not prefix or rel.startswith(f"{prefix}/"):
                yield FileStat(rel, len(data))

    def open_read(self, rel):
        if rel not in self.files:
            raise StorageError(f"not found: {rel}")
        return io.BytesIO(self.files[rel])

    def _delete(self, rel):
        del self.files[rel]
```

```toml
[storage]
backend = "memory"
```

Worth overriding:

- `_copy` if the server can copy by itself,
- `check` to report problems in `doctor` and before a run,
- `put_tree` if many small files can be sent together,
- `local_path` if files are readable on a local path,
- `open_range(rel, start, length)` if the target can read from an offset. The [viewer](viewer.md)
  uses it when you seek in a video. The default reads the file from the beginning and drops what
  comes before `start`.

The viewer calls `stat`, `open_read` and `open_range` from several threads at once.

Raise `StorageError` for everything that goes wrong. Paths are relative, use `/`, and have been checked
with `check_rel` when they reach `_write` through `put`.

## A resolver

A resolver gets a reference and an empty folder. It downloads into the folder or says why it cannot.

```python
from vkbackup.resolvers import Resolver
from vkbackup.resolvers.base import failure, inspect_file


class ExampleHostResolver(Resolver):
    name = "example-host"
    url_kinds = frozenset({"external"})

    @classmethod
    def matches(cls, ref):
        return super().matches(ref) and "//files.example.org/" in (ref.url or "")

    def resolve(self, ref, workdir):
        dest = workdir / "file"
        got = self.ctx.client.download(ref.url, dest, max_bytes=self.ctx.max_bytes)
        return failure(got) or inspect_file(dest, name=ref.url, content_type=got.content_type)
```

- Use `self.ctx.client` for all requests, or `self.ctx.session_client` with `needs_session = True`.
  They apply the pacing and the circuit breaker.
- Plugins are asked before the built-in resolvers.
- Raise `vkbackup.errors.SafetyStop` if the run should pause.
- Items that already have a final status are only offered again with `fetch --retry-failed`.

## An enricher

```python
import shutil

from vkbackup.enrichers import Enricher


class PngEnricher(Enricher):
    name = "png"
    version = 1  # increase to have existing copies rebuilt
    extensions = frozenset({"png"})

    def enrich(self, src, dst, meta):
        shutil.copy(src, dst)
        ...  # embed meta.date_iso, meta.primary.chat_title and so on, then check the result
```

Never change `src`. Raise `vkbackup.errors.EnrichError` if the result is not right. `problem()` can
return a message if a required program is missing.

## Logging

Use `logging.getLogger("vkbackup.plugin.<name>")`. Messages below the `vkbackup` logger go to the
console and the JSON log, and they are redacted.
