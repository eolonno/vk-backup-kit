"""The storage interface.

``put``, ``copy`` and ``move`` are implemented here on top of a few primitives, so that
read-back verification is the same for every backend and a plugin cannot forget it.
There is deliberately no public ``delete``.
"""

from __future__ import annotations

import io
import shutil
from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, ClassVar, Self

from vkbackup.config import resolve_path
from vkbackup.errors import ConfigError, StorageError
from vkbackup.util import CHUNK, sha256_file, sha256_stream


@dataclass(frozen=True, slots=True)
class FileStat:
    path: str  # relative to the backend root, '/'-separated
    size: int


class Options:
    """Typed access to a backend's option table; rejects unknown keys."""

    def __init__(self, values: Mapping[str, Any], base_dir: Path, where: str) -> None:
        self._values = dict(values)
        self._base = base_dir
        self._where = where
        self._known: set[str] = set()

    def _get(self, key: str, kind: type, default: Any) -> Any:
        self._known.add(key)
        value = self._values.get(key, default)
        if value is None:
            raise ConfigError(f"{self._where}.{key}: required")
        if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
            raise ConfigError(f"{self._where}.{key}: expected {kind.__name__}, got {value!r}")
        return value

    def string(self, key: str, default: str | None = None) -> str:
        value: str = self._get(key, str, default)
        return value

    def integer(self, key: str, default: int | None = None) -> int:
        value: int = self._get(key, int, default)
        return value

    def path(self, key: str, default: str | None = None) -> Path:
        value = self.string(key, default)
        if not value:
            raise ConfigError(f"{self._where}.{key}: must not be empty")
        return resolve_path(value, self._base)

    def strings(self, key: str) -> list[str]:
        value = self._get(key, list, [])
        if not all(isinstance(v, str) for v in value):
            raise ConfigError(f"{self._where}.{key}: expected an array of strings")
        return list(value)

    def finish(self) -> None:
        if unknown := sorted(self._values.keys() - self._known):
            raise ConfigError(f"{self._where}.{unknown[0]}: unknown option")


class _Limited(io.RawIOBase):
    """The next ``length`` bytes of a stream."""

    def __init__(self, stream: IO[bytes], length: int) -> None:
        self._stream = stream
        self._left = length

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        data = self._stream.read(min(len(buffer), self._left))
        buffer[: len(data)] = data
        self._left -= len(data)
        return len(data)


def limited(stream: IO[bytes], length: int) -> IO[bytes]:
    return io.BufferedReader(_Limited(stream, length))


def check_rel(rel: str) -> str:
    """Reject anything that could escape the backend root."""
    if not rel or "\\" in rel or "\0" in rel or any(p in ("", ".", "..") for p in rel.split("/")):
        raise StorageError(f"unsafe storage path: {rel!r}")
    return rel


class StorageBackend(ABC):
    """A place to keep files, addressed by relative paths."""

    name: ClassVar[str]
    #: `storage.id` of the config, if set.
    configured_id: str = ""

    # -- to implement -------------------------------------------------------------------

    @classmethod
    @abstractmethod
    def from_options(cls, options: Options) -> Self:
        """Build the backend from its ``options`` table in the config."""

    @property
    @abstractmethod
    def identity(self) -> str:
        """Stable, secret-free description of the target; the default for `key`."""

    @property
    def key(self) -> str:
        """The name of this storage in the catalog.

        The identity changes when the same files are reached in another way, for example from
        a container. A configured id does not.
        """
        return self.configured_id or self.identity

    @abstractmethod
    def _write(self, local: Path, rel: str) -> None:
        """Upload a local file, replacing ``rel``. Should be atomic where possible."""

    @abstractmethod
    def put_stream(self, stream: IO[bytes], rel: str, size: int) -> None:
        """Store exactly ``size`` bytes without buffering all of them. Not verified."""

    @abstractmethod
    def stat(self, rel: str) -> FileStat | None:
        """File information, or None if ``rel`` is not a file."""

    @abstractmethod
    def list(self, prefix: str = "") -> Iterator[FileStat]:
        """All files below ``prefix``, recursively. Empty if it does not exist."""

    @abstractmethod
    def open_read(self, rel: str) -> AbstractContextManager[IO[bytes]]:
        """Open a file for streaming; raises StorageError if it cannot be read."""

    @abstractmethod
    def _delete(self, rel: str) -> None:
        """Remove one file. Only called for the source of a verified move."""

    # -- optional overrides -------------------------------------------------------------

    def _copy(self, src: str, dst: str) -> None:
        """Copy within the backend; override when the server can do it."""
        stat = self.stat(src)
        if stat is None:
            raise StorageError(f"not found: {src}")
        with self.open_read(src) as stream:
            self.put_stream(stream, dst, stat.size)

    def check(self) -> None:  # noqa: B027 - optional hook
        """Raise StorageError if the target is unusable. Must not change anything."""

    def local_path(self, rel: str) -> Path | None:
        """A readable local path, if the backend has one (avoids a temporary copy)."""
        return None

    def open_range(self, rel: str, start: int, length: int) -> AbstractContextManager[IO[bytes]]:
        """Open ``length`` bytes from offset ``start``; used by the viewer to seek in videos.

        The default reads and drops everything before ``start``. Override it if the target
        can seek.
        """
        return self._skip_to(rel, start, length)

    @contextmanager
    def _skip_to(self, rel: str, start: int, length: int) -> Iterator[IO[bytes]]:
        with self.open_read(rel) as stream:
            while start > 0 and (skipped := stream.read(min(start, CHUNK))):
                start -= len(skipped)
            yield limited(stream, length)

    def put_tree(self, root: Path, files: Mapping[str, str]) -> dict[str, str]:
        """Upload ``root/rel`` to ``rel`` for each ``{rel: sha256}``, with verification.

        Returns ``{rel: error}`` for the files that failed.
        """
        errors: dict[str, str] = {}
        for rel, sha in files.items():
            try:
                self.put(root / rel, rel, sha)
            except StorageError as exc:
                errors[rel] = str(exc)
        return errors

    # -- shared behaviour ---------------------------------------------------------------

    def exists(self, rel: str) -> bool:
        return self.stat(rel) is not None

    def sha256(self, rel: str) -> str:
        """Hash of the stored bytes, always computed by reading them back."""
        with self.open_read(check_rel(rel)) as stream:
            return sha256_stream(stream)[0]

    def put(self, local: Path, rel: str, sha256: str | None = None) -> str:
        """Upload, read back and compare. Returns the sha256."""
        expected = sha256 or sha256_file(local)
        self._write(local, check_rel(rel))
        self._verify(rel, expected)
        return expected

    def copy(self, src: str, dst: str, sha256: str | None = None) -> None:
        """Verified copy inside the backend. Refuses to overwrite."""
        expected = self._prepare(src, dst, sha256)
        self._copy(src, dst)
        self._verify(dst, expected)

    def move(self, src: str, dst: str, sha256: str | None = None) -> None:
        """Copy, verify, and only then remove the source. Refuses to overwrite."""
        self.copy(src, dst, sha256)
        self._delete(src)

    def download(self, rel: str, dest: Path) -> None:
        with self.open_read(check_rel(rel)) as stream, dest.open("wb") as out:
            shutil.copyfileobj(stream, out, CHUNK)

    def _prepare(self, src: str, dst: str, sha256: str | None) -> str:
        check_rel(src)
        if self.exists(check_rel(dst)):
            raise StorageError(f"refusing to overwrite {dst}")
        return sha256 or self.sha256(src)

    def _verify(self, rel: str, expected: str) -> None:
        if self.sha256(rel) != expected:
            raise StorageError(f"read-back mismatch for {rel}")
