"""Files on a local or mounted file system."""

from __future__ import annotations

import os
import shutil
import uuid
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, suppress
from pathlib import Path
from typing import IO, Self

from vkbackup.errors import StorageError
from vkbackup.storage.base import FileStat, Options, StorageBackend, check_rel, limited
from vkbackup.util import CHUNK, files_below

_TMP_PREFIX = ".vkbackup-"


class LocalBackend(StorageBackend):
    name = "local"

    def __init__(self, root: Path) -> None:
        self.root = root.absolute()
        #: Paths that only the owner may read.
        self.private: set[str] = set()

    @classmethod
    def from_options(cls, options: Options) -> Self:
        return cls(options.path("path"))

    @property
    def identity(self) -> str:
        return f"local:{self.root}"

    def _path(self, rel: str) -> Path:
        return self.root / check_rel(rel)

    def _write(self, local: Path, rel: str) -> None:
        try:
            with local.open("rb") as stream:
                self.put_stream(stream, rel, local.stat().st_size)
        except OSError as exc:
            raise StorageError(f"cannot read {local}: {exc.strerror}") from exc

    def put_stream(self, stream: IO[bytes], rel: str, size: int) -> None:
        """Write to a temporary file, fsync, then rename into place."""
        target = self._path(rel)
        tmp = target.with_name(f"{_TMP_PREFIX}{uuid.uuid4().hex}.part")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            if rel in self.private:
                tmp.touch(mode=0o600)
            with tmp.open("wb") as out:
                shutil.copyfileobj(stream, out, CHUNK)
                out.flush()
                os.fsync(out.fileno())
            if (written := tmp.stat().st_size) != size:
                raise StorageError(f"short write for {rel}: {written} of {size} bytes")
            tmp.replace(target)
            self._sync_dir(target.parent)
        except OSError as exc:
            raise StorageError(f"cannot write {rel}: {exc.strerror}") from exc
        finally:
            tmp.unlink(missing_ok=True)

    @staticmethod
    def _sync_dir(path: Path) -> None:
        """Make the rename durable. Not every platform or mount supports this."""
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)

    def stat(self, rel: str) -> FileStat | None:
        path = self._path(rel)
        return FileStat(rel, path.stat().st_size) if path.is_file() else None

    def list(self, prefix: str = "") -> Iterator[FileStat]:
        base = self._path(prefix) if prefix else self.root
        try:
            paths = sorted(files_below(base))
        except OSError as exc:  # a part of the list would look as if the rest were gone
            raise StorageError(f"cannot list {prefix or self.root}: {exc.strerror}") from exc
        for path in paths:
            if path.name.startswith(_TMP_PREFIX):
                continue
            with suppress(FileNotFoundError):  # just removed
                size = path.stat().st_size
                yield FileStat(path.relative_to(self.root).as_posix(), size)

    def open_read(self, rel: str) -> AbstractContextManager[IO[bytes]]:
        try:
            return self._path(rel).open("rb")
        except OSError as exc:
            raise StorageError(f"cannot read {rel}: {exc.strerror}") from exc

    @contextmanager
    def open_range(self, rel: str, start: int, length: int) -> Iterator[IO[bytes]]:
        with self.open_read(rel) as stream:
            stream.seek(start)
            yield limited(stream, length)

    def move(self, src: str, dst: str, sha256: str | None = None) -> None:
        """A rename within one directory tree is atomic and never rewrites the data."""
        source, target = self._path(src), self._path(dst)
        if target.exists():
            raise StorageError(f"refusing to overwrite {dst}")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)
        except OSError as exc:
            raise StorageError(f"cannot move {src}: {exc.strerror}") from exc

    def _delete(self, rel: str) -> None:
        self._path(rel).unlink()

    def local_path(self, rel: str) -> Path | None:
        path = self._path(rel)
        return path if path.is_file() else None

    def check(self) -> None:
        existing = next(p for p in (self.root, *self.root.parents) if p.exists())
        if not existing.is_dir() or not os.access(existing, os.W_OK):
            raise StorageError(f"{existing} is not a writable directory")
