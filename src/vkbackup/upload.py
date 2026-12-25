"""An archive that comes over the control socket, written into the import folder.

It is never held in memory as a whole. Until it is complete, it has a hidden name, which the worker
does not look at. Names are made here, so none from a browser ever reaches the disk.
"""

from __future__ import annotations

import errno
import os
import shutil
import threading
import time
import uuid
import zipfile
from contextlib import suppress
from pathlib import Path
from typing import Protocol

from vkbackup.errors import RefusedError

#: Seconds without any data after which an upload ends.
IDLE_S = 60.0
_CHUNK = 1 << 20
_SPARE = 100_000_000  # the import needs some space as well
_SIGNATURE = b"PK\x03\x04"
_FULL = (errno.ENOSPC, errno.EDQUOT)


class CutOffError(Exception):
    """The client has left or stands still."""


class Stream(Protocol):
    def read1(self, size: int, /) -> bytes: ...


class Body:
    """What is left of a request with a known length."""

    def __init__(self, stream: Stream, size: int) -> None:
        self._stream, self.left = stream, size

    def read(self) -> bytes:
        try:
            data = self._stream.read1(min(self.left, _CHUNK))
        except OSError as exc:  # must not look like a problem of the disk
            raise CutOffError from exc
        if not data:
            raise CutOffError
        self.left -= len(data)
        return data


class Uploads:
    def __init__(self) -> None:
        self._one = threading.Lock()
        self._part: Path | None = None
        self._closed = False

    def clean(self, folder: Path) -> None:
        """Remove what a killed worker has left."""
        if not self._one.acquire(blocking=False):
            return  # an upload has already begun
        try:
            with suppress(OSError):  # the folder may be missing or read-only
                for part in folder.glob(".upload-*.part"):
                    part.unlink()
        finally:
            self._one.release()

    def close(self) -> None:
        """The worker ends, and with it a running upload. Its thread is not waited for."""
        self._closed = True
        if part := self._part:
            with suppress(OSError):
                part.unlink(missing_ok=True)

    def receive(self, folder: Path, body: Body) -> None:
        if not self._one.acquire(blocking=False):
            raise RefusedError("busy")
        try:
            self._receive(folder, body)
        except OSError as exc:
            code = "no_space" if exc.errno in _FULL else "not_writable"
            raise RefusedError(code) from exc
        finally:
            self._one.release()

    def _receive(self, folder: Path, body: Body) -> None:
        if shutil.disk_usage(folder).free < body.left + _SPARE:
            raise RefusedError("no_space")
        name = uuid.uuid4().hex[:12]
        self._part = part = folder / f".upload-{name}.part"
        try:
            # Only the owner can read it, from the first moment.
            with os.fdopen(
                os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
            ) as file:
                if self._closed:  # it may have looked for the part before there was one
                    raise CutOffError
                head = b""
                while body.left:
                    data = body.read()
                    head = (head + data[:4])[:4]
                    if not _SIGNATURE.startswith(head):
                        raise RefusedError("not_zip")
                    file.write(data)
                file.flush()
                os.fsync(file.fileno())
            if not zipfile.is_zipfile(part):  # its end is missing
                raise RefusedError("not_zip")
            part.rename(folder / f"upload-{time.strftime('%Y%m%d-%H%M%S')}-{name}.zip")
        finally:
            with suppress(OSError):
                part.unlink(missing_ok=True)
