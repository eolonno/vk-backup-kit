"""Media files for the viewer: where to read them, byte ranges and thumbnails."""

from __future__ import annotations

import dataclasses
import io
import mimetypes
import os
import re
import threading
import uuid
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from PIL import Image, ImageOps

from vkbackup.errors import StorageError
from vkbackup.storage import RcloneBackend, StorageBackend
from vkbackup.viewer.queries import MediaFile

THUMB_PX = 400
_MAX_SOURCE_BYTES = 100 << 20
_MAX_PIXELS = 100_000_000
_SHA_RE = re.compile(r"[0-9a-f]{64}")
_RANGE_RE = re.compile(r"bytes=([0-9]{0,18})-([0-9]{0,18})")
_PART_RE = re.compile(r"[0-9a-f]{32}\.part")
_TYPE_RE = re.compile(r"[a-z0-9.+-]+/[a-z0-9.+-]+")
#: What a browser may show by itself. Everything else (HTML, SVG, PDF, ...) is a download,
#: because it could run scripts with access to the viewer.
_INLINE_RE = re.compile(r"(?:image/(?!svg)|audio/|video/)[a-z0-9.+-]+")


#: The usual formats of photos. Pillow knows many more, and starts other programs for some (EPS).
_FORMATS = ("JPEG", "PNG", "GIF", "WEBP", "BMP")


class RangeError(Exception):
    """The requested range is outside the file."""


class BusyError(Exception):
    """Too many transfers at once."""


class Slots:
    """Limits how many transfers from a remote run at once. Local files need no limit."""

    def __init__(self, count: int, wait_s: float = 20) -> None:
        self._free = threading.BoundedSemaphore(count)
        self._wait_s = wait_s

    @contextmanager
    def use(self, backend: StorageBackend, path: str) -> Iterator[None]:
        if backend.local_path(path) is not None:
            yield
            return
        if not self._free.acquire(timeout=self._wait_s):
            raise BusyError
        try:
            yield
        finally:
            self._free.release()


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """(start, length), or None for the whole file.

    Several ranges at once and malformed headers are ignored, as the HTTP standard allows.
    """
    match = _RANGE_RE.fullmatch((header or "").replace(" ", ""))
    if match is None or match[0] == "bytes=-":
        return None
    first, last = match[1], match[2]
    if not first:
        length = min(int(last), size)
        if length == 0:
            raise RangeError
        return size - length, length
    start = int(first)
    if last and int(last) < start:
        return None
    if start >= size:
        raise RangeError
    end = min(int(last), size - 1) if last else size - 1
    return start, end - start + 1


def content_type(file: MediaFile) -> tuple[str, bool]:
    """(Content-Type, whether the browser may show it)."""
    value = file.media_type.split(";")[0].strip().lower()
    if not _TYPE_RE.fullmatch(value) or value == "application/octet-stream":
        value = mimetypes.guess_type(f"x.{file.ext}")[0] or "application/octet-stream"
    if _INLINE_RE.fullmatch(value):
        return value, True
    return "application/pdf" if value == "application/pdf" else "application/octet-stream", False


@dataclass(frozen=True, slots=True)
class Source:
    """One readable copy of a file."""

    backend: StorageBackend
    path: str
    size: int
    etag: str
    slots: Slots

    @contextmanager
    def open(self, start: int, length: int) -> Iterator[IO[bytes]]:
        with (
            self.slots.use(self.backend, self.path),
            self.backend.open_range(self.path, start, length) as stream,
        ):
            yield stream


class MediaStore:
    """Chooses between the original and the enriched copy."""

    def __init__(
        self, primary: StorageBackend, enriched: StorageBackend, prefer_enriched: bool
    ) -> None:
        self.primary = primary
        self.enriched = enriched
        self.prefer_enriched = prefer_enriched
        self._sizes: OrderedDict[tuple[str, str | None], int] = OrderedDict()
        # Apart from each other, so that paused videos do not block the thumbnails.
        self._streams = Slots(8)
        self._short = Slots(4)
        for backend in (primary, enriched):
            if isinstance(backend, RcloneBackend):
                backend.stat_timeout_s = 30.0
        self._lock = threading.Lock()

    def source(self, file: MediaFile) -> Source:
        if self.prefer_enriched and file.enriched:
            size = self._enriched_size(file.enriched, file.enriched_sha256)
            if size is not None:
                etag = file.enriched_sha256 or f"{file.sha256}-enriched"
                return Source(self.enriched, file.enriched, size, etag, self._streams)
        if file.original is None:
            raise StorageError("the file is not in the storage")
        return Source(self.primary, file.original, file.size, file.sha256, self._streams)

    def _enriched_size(self, path: str, content: str | None) -> int | None:
        """The catalog only knows the size of originals. Asking rclone is slow: remember it.

        `content` is the hash of the copy, which changes when `metadata` writes it again.
        """
        key = path, content
        with self._lock:
            if key in self._sizes:
                self._sizes.move_to_end(key)
                return self._sizes[key]
        try:
            with self._short.use(self.enriched, path):
                stat = self.enriched.stat(path)
        except StorageError:
            return None
        if stat is None:
            return None
        with self._lock:
            self._sizes[key] = stat.size
            if len(self._sizes) > 10_000:
                self._sizes.popitem(last=False)
        return stat.size

    def read_original(self, file: MediaFile) -> bytes:
        """The whole file, for a thumbnail."""
        if file.original:
            source = Source(self.primary, file.original, file.size, "", self._short)
        else:
            source = dataclasses.replace(self.source(file), slots=self._short)
        if source.size > _MAX_SOURCE_BYTES:
            raise StorageError("too large for a thumbnail")
        with source.open(0, source.size) as stream:
            return stream.read()


def render_thumbnail(data: bytes) -> bytes:
    """WebP of at most 400 pixels, upright. Raises ValueError if it is not an image."""
    try:
        with Image.open(io.BytesIO(data), formats=_FORMATS) as image:
            if image.width * image.height > _MAX_PIXELS:
                raise ValueError("too many pixels")
            image.draft("RGB", (THUMB_PX, THUMB_PX))  # decodes large JPEGs much faster
            image.thumbnail((THUMB_PX, THUMB_PX))
            upright = ImageOps.exif_transpose(image)
            alpha = "A" in upright.getbands() or "transparency" in upright.info
            out = io.BytesIO()
            upright.convert("RGBA" if alpha else "RGB").save(out, "WEBP", quality=80)
            return out.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(f"not a readable image: {type(exc).__name__}") from exc


class ThumbCache:
    """Thumbnails on the local disk. The least recently used go when the limit is reached."""

    def __init__(self, root: Path, max_bytes: int) -> None:
        self.root = root
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        for leftover in root.glob("[0-9a-f][0-9a-f]/*.part"):
            if _PART_RE.fullmatch(leftover.name):
                leftover.unlink(missing_ok=True)
        self._total = sum(size for _mtime, size, _path in self._entries())

    def _path(self, sha256: str) -> Path:
        if not _SHA_RE.fullmatch(sha256):
            raise ValueError("not a sha256")
        return self.root / sha256[:2] / f"{sha256}-{THUMB_PX}.webp"

    def _entries(self) -> list[tuple[int, int, Path]]:
        """Only our own files: the folder may be shared with others."""
        found = []
        for path in self.root.glob(f"[0-9a-f][0-9a-f]/*-{THUMB_PX}.webp"):
            if not _SHA_RE.fullmatch(path.name.removesuffix(f"-{THUMB_PX}.webp")):
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            found.append((stat.st_mtime_ns, stat.st_size, path))
        return found

    def get(self, sha256: str) -> bytes | None:
        path = self._path(sha256)
        try:
            data = path.read_bytes()
            os.utime(path)
        except OSError:
            return None
        return data

    def put(self, sha256: str, data: bytes) -> None:
        path = self._path(sha256)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        tmp = path.with_name(f"{uuid.uuid4().hex}.part")
        with self._lock:
            try:
                old = path.stat().st_size if path.exists() else 0
                tmp.write_bytes(data)
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)
            self._total += len(data) - old
            if self._total > self.max_bytes:
                self._evict()

    def _evict(self) -> None:
        """Down to 90 %, so that not every new thumbnail has to clean up."""
        entries = sorted(self._entries())
        self._total = sum(size for _mtime, size, _path in entries)
        for _mtime, size, path in entries:
            if self._total <= self.max_bytes * 0.9:
                break
            path.unlink(missing_ok=True)
            self._total -= size
