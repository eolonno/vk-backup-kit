"""A finished copy of the catalog: for the web app, and in the storage as a backup.

The catalog in the state folder is written during a run. Readers get a copy instead, which is
always complete and is replaced in one step.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from vkbackup.catalog import SCHEMA_VERSION, Catalog
from vkbackup.config import Config
from vkbackup.errors import StorageError, VkBackupError
from vkbackup.logs import log_event
from vkbackup.storage import StorageBackend, create_backends, storage_name
from vkbackup.util import write_json_atomic

log = logging.getLogger("vkbackup.publish")

#: In the catalog while an import runs, so that half of one is never published.
IMPORT_RUNNING = "import_running"
_SPARE_BYTES = 64 << 20


class PublishError(VkBackupError):
    """The copy could not be made or stored. The catalog itself is not affected."""


def is_enabled(cfg: Config) -> bool:
    return bool(cfg.publish.path or cfg.publish.upload)


def publish(cfg: Config, catalog: Catalog) -> None:
    """Replace the published copy and, if configured, the one in the storage."""
    if catalog.get_meta(IMPORT_RUNNING):
        raise PublishError("the last import did not finish; run `vkbackup index` again")
    target = cfg.publish.path or cfg.state.dir / "upload.sqlite"
    try:
        with _copy(catalog, target) as copy:
            size = copy.stat().st_size
            if cfg.publish.path:
                copy.replace(target)
                copy = target
                log_event(log, "published", "catalog published", bytes=size)
            if cfg.publish.upload:
                _upload(cfg, create_backends(cfg)[0], copy, size)
    except (OSError, sqlite3.Error) as exc:
        raise PublishError(f"the catalog could not be published: {exc}") from exc
    except StorageError as exc:
        raise PublishError(f"the catalog could not be stored: {exc}") from exc


@contextmanager
def _part(target: Path) -> Iterator[Path]:
    """A temporary file next to ``target``; also removes those of a killed process."""
    target.parent.mkdir(parents=True, exist_ok=True)
    for old in target.parent.glob(f".{target.name}.*.part*"):
        old.unlink(missing_ok=True)
    part = target.with_name(f".{target.name}.{uuid.uuid4().hex[:8]}.part")
    try:
        yield part
    finally:
        for path in (part, part.with_name(f"{part.name}-journal")):
            path.unlink(missing_ok=True)


@contextmanager
def _copy(catalog: Catalog, target: Path) -> Iterator[Path]:
    """A complete copy next to ``target`` in a single file, without a WAL."""
    with _part(target) as part:
        pages, page_size = (
            catalog.db.execute(f"PRAGMA {name}").fetchone()[0]
            for name in ("page_count", "page_size")
        )
        needed = pages * page_size + _SPARE_BYTES
        if shutil.disk_usage(target.parent).free < needed:
            raise PublishError(
                f"not enough free space in {target.parent} for a copy of the catalog"
            )
        part.touch(mode=0o600)  # it has all messages; SQLite would let everyone read it
        with closing(sqlite3.connect(part)) as db:
            catalog.db.backup(db)
            db.execute("PRAGMA journal_mode = DELETE")
        with part.open("rb") as handle:
            os.fsync(handle.fileno())
        yield part


# -- the copy in the storage ------------------------------------------------------------


def _record_path(cfg: Config) -> Path:
    return cfg.state.dir / "uploaded.json"


def _read_record(cfg: Config) -> dict[str, Any]:
    try:
        data = json.loads(_record_path(cfg).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_record(cfg: Config, storage: StorageBackend, size: int, *, pending: bool) -> None:
    write_json_atomic(
        _record_path(cfg),
        {
            "storage": storage_name(cfg, storage),
            "path": cfg.publish.remote_path,
            "size": size,
            "pending": pending,
        },
    )


def _upload(cfg: Config, storage: StorageBackend, copy: Path, size: int) -> None:
    """Upload and read back. Never replaces a catalog that this state folder does not know.

    Otherwise a new and nearly empty state folder would destroy the record of a whole backup.
    """
    rel = cfg.publish.remote_path
    record = _read_record(cfg)
    ours = record.get("storage") == storage_name(cfg, storage) and record.get("path") == rel
    if not (ours and record.get("pending")):  # else our own upload was interrupted
        found = storage.stat(rel)
        if found is not None and not (ours and record.get("size") == found.size):
            raise PublishError(
                f"{rel} in the storage is a catalog that was not written from this state folder,"
                " so it is not replaced. To continue that backup, use an empty state.dir and run"
                " `vkbackup restore-catalog`; to keep both, change publish.remote_path"
            )
    _write_record(cfg, storage, size, pending=True)
    storage.put(copy, rel)
    _write_record(cfg, storage, size, pending=False)
    log_event(log, "catalog_uploaded", "catalog stored and verified", bytes=size)


def restore(cfg: Config) -> None:
    """Bring the catalog back from the storage into a state folder without one."""
    target = cfg.state.dir / "catalog.sqlite"
    if target.exists():
        raise VkBackupError(f"there is already a catalog in {cfg.state.dir}; it is not replaced")
    storage, rel = create_backends(cfg)[0], cfg.publish.remote_path
    found = storage.stat(rel)
    if found is None:
        raise VkBackupError(f"there is no catalog at {rel} in the storage")
    with _part(target) as part:
        storage.download(rel, part)
        part.chmod(0o600)
        _check(part)
        size = part.stat().st_size
        for suffix in ("-wal", "-shm"):  # leftovers would be applied to the new file
            target.with_name(target.name + suffix).unlink(missing_ok=True)
        _write_record(cfg, storage, size, pending=False)
        part.replace(target)
    log_event(log, "catalog_restored", "catalog restored from the storage", bytes=size)


def _check(path: Path) -> None:
    try:
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            healthy = db.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    except sqlite3.Error:
        version, healthy = 0, False
    if not healthy or not version:
        raise VkBackupError("the catalog in the storage is damaged or not a catalog")
    if version > SCHEMA_VERSION:
        raise VkBackupError("the catalog in the storage was made by a newer version of vkbackup")
