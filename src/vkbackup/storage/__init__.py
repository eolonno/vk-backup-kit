"""Storage backends."""

from __future__ import annotations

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
    primary.configured_id = cfg.storage.id
    if not cfg.enriched.backend:
        return primary, primary
    return primary, create_backend(
        cfg.enriched.backend, cfg.enriched.options, cfg.base_dir, "enriched"
    )


__all__ = [
    "FileStat",
    "LocalBackend",
    "Options",
    "RcloneBackend",
    "StorageBackend",
    "create_backend",
    "create_backends",
]
