"""A finished copy of the catalog: for the web app, and in the storage as a backup.

The catalog in the state folder is written during a run. Readers get a copy instead, which is
always complete and is replaced in one step.
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import shutil
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from vkbackup.catalog import SCHEMA_VERSION, Catalog, describe, is_damage
from vkbackup.config import Config
from vkbackup.errors import ConfigError, StorageError, VkBackupError
from vkbackup.logs import log_event
from vkbackup.storage import LocalBackend, StorageBackend, create_backends
from vkbackup.util import now_iso

log = logging.getLogger("vkbackup.publish")

#: In the catalog while an import runs, so that half of one is never published.
IMPORT_RUNNING = "import_running"
_SPARE_BYTES = 64 << 20
#: One page. SQLite takes some shorter files for a new, empty catalog.
SMALLEST_CATALOG = 512


class PublishError(VkBackupError):
    """The copy could not be made or stored. The catalog itself is not affected."""


def is_enabled(cfg: Config) -> bool:
    return bool(cfg.publish.path or cfg.publish.upload)


def publish(cfg: Config, catalog: Catalog) -> None:
    """Replace the published copy and, if configured, the one in the storage."""
    try:
        if catalog.get_meta(IMPORT_RUNNING):
            raise PublishError("the last import did not finish; run `vkbackup index` again")
        if not catalog.totals()["conversations"]:
            raise PublishError("the catalog is empty; run `vkbackup index` first")
        target = cfg.publish.path or cfg.state.dir / "upload.sqlite"
        own = cfg.state.dir / "catalog.sqlite"
        if _same_file(target, own):
            raise ConfigError("publish.path: must not be the catalog itself")
        storage = _storage(cfg)
        if isinstance(storage, LocalBackend) and _same_file(
            target, storage.root / cfg.publish.remote_path
        ):
            # It would be replaced without a look at what is there.
            raise ConfigError(
                "publish.path: is the copy in the storage; use publish.upload for that"
            )
        upload_id = _new_upload_id(catalog) if cfg.publish.upload else 0
        with _copy(cfg, catalog, target, upload_id) as copy:
            size = copy.stat().st_size
            if cfg.publish.path:
                copy.replace(target)
                copy = target
                log_event(log, "published", "catalog published", bytes=size)
            if cfg.publish.upload and storage:
                _upload(cfg, catalog, storage, copy, size)
    except sqlite3.Error as exc:
        raise PublishError(explain(cfg, exc)) from exc
    except OSError as exc:
        raise PublishError(f"the catalog could not be published: {exc}") from exc
    except StorageError as exc:
        raise PublishError(f"the catalog could not be stored: {exc}") from exc


def published_copy(cfg: Config) -> str:
    """``good``, ``newer`` (version), ``damaged``, ``unknown`` if it cannot be read, or nothing."""
    path = cfg.publish.path
    if path is None or _same_file(path, cfg.state.dir / "catalog.sqlite"):
        return ""
    try:
        if path.stat().st_size < SMALLEST_CATALOG:
            return ""  # nothing in it to save
        problem = _problem(path)
        if not problem:
            return "good"
        return "newer" if "newer version" in problem else "damaged"
    except FileNotFoundError:
        return ""
    except (OSError, sqlite3.Error):
        return "unknown"


def damage_message(cfg: Config) -> str:
    """How to go on without losing the best copy that is left."""
    path, state = cfg.publish.path, published_copy(cfg)
    away = f"move catalog.sqlite* out of {cfg.state.dir} and"
    use_published = f"{away} put a copy of that file there as catalog.sqlite"
    use_stored = f"{away} run `vkbackup restore-catalog`"
    if state == "unknown":
        advice = f"{path} cannot be read now, but may be a good copy. Make it readable first"
    elif state == "newer":
        advice = f"{path} was made by a newer version of vkbackup. Save it, and use that version"
    elif state == "good" and cfg.publish.upload:
        advice = (
            f"There may be two good copies: {path}, so save it first, and the one in the storage."
            f" Usually the first is newer. To go back to it, {use_published}. For the one in the"
            f" storage, {use_stored}"
        )
    elif state == "good":
        advice = (
            f"{path} may be the last good one, so save it first. To go back to it, {use_published}"
        )
    elif cfg.publish.upload:
        advice = (
            f"To go back to the copy in the storage, {use_stored}. If nothing is stored there, "
        )
        if state == "damaged":
            advice += (
                f"{path} is damaged too, but may be all that is left, so save it before you"
                " run `vkbackup index`"
            )
        else:
            advice += f"use a backup of {cfg.state.dir}, or start again with `vkbackup index`"
    elif state == "damaged":
        advice = (
            f"{path} is damaged too, but may be all that is left, so save it first."
            f" To start again, {away} run `vkbackup index`"
        )
    else:
        advice = f"There is no other good copy that vkbackup knows; use a backup of {cfg.state.dir}"
    return f"the catalog is damaged, so no copy of it is replaced. {advice}"


def explain(cfg: Config, exc: sqlite3.Error) -> str:
    if is_damage(exc):
        return damage_message(cfg)
    return f"the catalog cannot be used now: {describe(exc)}"


def _storage(cfg: Config) -> StorageBackend | None:
    try:
        return create_backends(cfg)[0]
    except ConfigError:
        if cfg.publish.upload:
            raise
        return None  # a copy for the web app alone needs no storage


def _same_file(one: Path, other: Path) -> bool:
    try:
        return one.resolve() == other.resolve() or one.samefile(other)  # such as a bind mount
    except OSError:  # one of them does not exist or cannot be read
        return False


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
def _copy(cfg: Config, catalog: Catalog, target: Path, upload_id: int) -> Iterator[Path]:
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
            # True for this state folder only, not for one that is restored from the copy.
            db.execute("DELETE FROM meta WHERE key = ?", (_UPLOAD_PENDING,))
            db.commit()
            db.execute(f"PRAGMA application_id = {upload_id}")
        if _problem(part):  # a copy has the same damage, and must not replace a good one
            raise PublishError(damage_message(cfg))
        with part.open("rb") as handle:
            os.fsync(handle.fileno())
        yield part


# -- the copy in the storage ------------------------------------------------------------
#
# Every upload gets a random id. It is in the header of the stored file, where it can be read
# without a download, and the catalog remembers all ids it was uploaded with. A stored catalog
# whose id is remembered is an older state of this one, so nothing is lost by replacing it. Any
# other one, for example from a second computer or from before the state was lost, is kept.

_UPLOAD_ID = "upload_id:"
_UPLOAD_PENDING = "upload_pending"
_UPLOADED = "uploaded"  # which state is in which storage
_MAGIC = b"SQLite format 3\0"
_ID_OFFSET = 68  # "application id" in the header of an SQLite file
_HEADER_BYTES = 100


def _new_upload_id(catalog: Catalog) -> int:
    upload_id = secrets.randbelow(2**31 - 1) + 1
    catalog.set_meta(f"{_UPLOAD_ID}{upload_id}", now_iso())
    catalog.commit()
    return upload_id


def _stored_id(storage: StorageBackend, rel: str) -> int | None:
    """The id of the stored catalog, 0 if it has none, or None if it is not a catalog.

    Only for files of at least ``_HEADER_BYTES``: getting less is an error, not an answer.
    """
    header = b""
    with storage.open_range(rel, 0, _HEADER_BYTES) as stream:
        while len(header) < _HEADER_BYTES and (chunk := stream.read(_HEADER_BYTES - len(header))):
            header += chunk
    if len(header) < _HEADER_BYTES:
        raise StorageError(f"cannot read the beginning of {rel}")
    if not header.startswith(_MAGIC):
        return None
    return int.from_bytes(header[_ID_OFFSET : _ID_OFFSET + 4], "big")


def _require_replaceable(catalog: Catalog, storage: StorageBackend, rel: str, place: str) -> None:
    found = storage.stat(rel)
    if found is None:
        return
    too_short = 0 <= found.size < _HEADER_BYTES  # a negative size means that it is not known
    upload_id = None if too_short else _stored_id(storage, rel)
    if upload_id is None:  # not a catalog: only what is left of our own interrupted upload
        if catalog.get_meta(_UPLOAD_PENDING) != place:
            raise PublishError(
                f"{rel} in the storage is not a catalog, so it is not replaced. If you do not need"
                " it, for example after an interrupted upload, delete it; otherwise change"
                " publish.remote_path"
            )
    elif catalog.get_meta(f"{_UPLOAD_ID}{upload_id}") is None:
        raise PublishError(
            f"{rel} in the storage is a catalog that this one does not continue, so it is not"
            " replaced. To continue that backup, use an empty state.dir and run"
            " `vkbackup restore-catalog`; to keep both, change publish.remote_path"
        )


def _place(cfg: Config, storage: StorageBackend, *more: object) -> str:
    """Only a hash: the name can hold a password, and SQLite may leave deleted text in the file."""
    text = "\n".join([storage.identity, cfg.publish.remote_path, *map(str, more)])
    return hashlib.sha256(text.encode(errors="surrogateescape")).hexdigest()


def is_uploaded(cfg: Config, catalog: Catalog) -> bool:
    """Whether the storage got this state. An upload that was cut off does not count."""
    place = _place(cfg, create_backends(cfg)[0], *catalog.last_run())
    return catalog.get_meta(_UPLOADED) == place


def _upload(cfg: Config, catalog: Catalog, storage: StorageBackend, copy: Path, size: int) -> None:
    """Upload and read back."""
    rel = cfg.publish.remote_path
    place = _place(cfg, storage)
    _require_replaceable(catalog, storage, rel, place)
    if isinstance(storage, LocalBackend):
        storage.private.add(rel)
    catalog.set_meta(_UPLOAD_PENDING, place)
    catalog.delete_meta(_UPLOADED)
    catalog.commit()
    storage.put(copy, rel)
    catalog.delete_meta(_UPLOAD_PENDING)
    catalog.set_meta(_UPLOADED, _place(cfg, storage, *catalog.last_run()))
    catalog.commit()
    log_event(log, "catalog_uploaded", "catalog stored and verified", bytes=size)


def restore(cfg: Config) -> None:
    """Bring the catalog back from the storage into a state folder without one."""
    target = cfg.state.dir / "catalog.sqlite"
    if target.exists():
        raise VkBackupError(f"there is already a catalog in {cfg.state.dir}; it is not replaced")
    storage, rel = create_backends(cfg)[0], cfg.publish.remote_path
    try:
        if storage.stat(rel) is None:
            raise VkBackupError(f"there is no catalog at {rel} in the storage")
        with _part(target) as part:
            part.touch(mode=0o600)
            storage.download(rel, part)
            part.chmod(0o600)
            if problem := _problem(part):
                raise VkBackupError(f"the catalog in the storage {problem}")
            size = part.stat().st_size
            for suffix in ("-wal", "-shm"):  # leftovers would be applied to the new file
                target.with_name(target.name + suffix).unlink(missing_ok=True)
            part.replace(target)
    except (OSError, sqlite3.Error) as exc:
        reason = describe(exc) if isinstance(exc, sqlite3.Error) else exc
        raise VkBackupError(f"the catalog could not be restored: {reason}") from exc
    log_event(log, "catalog_restored", "catalog restored from the storage", bytes=size)


def _problem(path: Path) -> str:
    """What is wrong with a copy of a catalog, or nothing."""
    try:
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            healthy = db.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    except sqlite3.Error as exc:
        if not is_damage(exc):
            raise
        version, healthy = 0, False
    if not healthy or not version:
        return "is damaged or not a catalog"
    return "was made by a newer version of vkbackup" if version > SCHEMA_VERSION else ""
