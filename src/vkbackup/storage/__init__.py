"""Storage backends."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from vkbackup import plugins
from vkbackup.config import Config
from vkbackup.storage.base import FileStat, Options, StorageBackend
from vkbackup.storage.local import LocalBackend
from vkbackup.storage.rclone import RcloneBackend

BUILTIN: dict[str, type[StorageBackend]] = {"local": LocalBackend, "rclone": RcloneBackend}


def create_backend(
    name: str, options: dict[str, Any], base_dir: Path, where: str
) -> StorageBackend:
    cls = plugins.load_named(
        plugins.STORAGE_GROUP,
        StorageBackend,  # type: ignore[type-abstract]
        name,
        BUILTIN,
    )
    opts = Options(options, base_dir, f"{where}.options")
    backend = cls.from_options(opts)
    opts.finish()
    return backend


def create_backends(cfg: Config) -> tuple[StorageBackend, StorageBackend]:
    """(backend for originals, backend for enriched copies)."""
    primary = create_backend(cfg.storage.backend, cfg.storage.options, cfg.base_dir, "storage")
    if not cfg.enriched.backend:
        return primary, primary
    return primary, create_backend(
        cfg.enriched.backend, cfg.enriched.options, cfg.base_dir, "enriched"
    )


def storage_name(cfg: Config, primary: StorageBackend) -> str:
    """The name of the storage for originals in the catalog.

    The identity of a backend changes when the same files are reached in another way, for
    example from a container. A configured id does not.
    """
    return cfg.storage.id or primary.identity


_INLINE_OPTIONS = re.compile(
    r"""^(rclone:[^:,/]+),(?:"(?:[^"]|"")*"|'(?:[^']|'')*'|[^:"'])*(?=:|$)"""
)


def public_name(name: str) -> str:
    """A recorded name for the screen: a remote such as ``nc,pass=...:path`` can hold a password."""
    if not re.match(r"rclone:[^:,/]+,", name):
        return name
    shown, count = _INLINE_OPTIONS.subn(r"\1,[options hidden]", name)
    return shown if count else name.split(",")[0] + ",[options hidden]"


def enriched_name(cfg: Config, enriched: StorageBackend) -> str:
    """The same for enriched copies, which may have a storage of their own."""
    if not cfg.enriched.backend:
        return storage_name(cfg, enriched)
    return cfg.enriched.id or enriched.identity


__all__ = [
    "FileStat",
    "LocalBackend",
    "Options",
    "RcloneBackend",
    "StorageBackend",
    "create_backend",
    "create_backends",
    "enriched_name",
    "public_name",
    "storage_name",
]
