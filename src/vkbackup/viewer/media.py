"""Media files for the viewer: where to read them, byte ranges and thumbnails."""

from __future__ import annotations

import io
import mimetypes
import os
import re
import threading
import uuid
from collections import OrderedDict
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from PIL import Image, ImageOps

from vkbackup.errors import StorageError
from vkbackup.storage import StorageBackend
from vkbackup.viewer.queries import MediaFile

THUMB_PX = 400
_MAX_SOURCE_BYTES = 100 << 20
_MAX_PIXELS = 100_000_000
_SHA_RE = re.compile(r"[0-9a-f]{64}")
_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")
_TYPE_RE = re.compile(r"[a-z0-9.+-]+/[a-z0-9.+-]+")
#: What a browser may show by itself. Everything else (HTML, SVG, PDF, ...) is a download,
#: because it could run scripts with access to the viewer.
_INLINE_RE = re.compile(r"(?:image/(?!svg)|audio/|video/)[a-z0-9.+-]+")


class RangeError(Exception):
    """The requested range is outside the file."""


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

    def open(self, start: int, length: int) -> AbstractContextManager[IO[bytes]]:
        return self.backend.open_range(self.path, start, length)


class MediaStore:
    """Chooses between the original and the enriched copy."""

    def __init__(
        self, primary: StorageBackend, enriched: StorageBackend, prefer_enriched: bool
    ) -> None:
        self.primary = primary
        self.enriched = enriched
        self.prefer_enriched = prefer_enriched
        self._sizes: OrderedDict[str, int] = OrderedDict()
        self._lock = threading.Lock()

    def source(self, file: MediaFile) -> Source:
        if self.prefer_enriched and file.enriched:
            size = self._enriched_size(file.enriched)
            if size is not None:
                etag = file.enriched_sha256 or f"{file.sha256}-enriched"
                return Source(self.enriched, file.enriched, size, etag)
        if file.original is None:
            raise StorageError("the file is not in the storage")
        return Source(self.primary, file.original, file.size, file.sha256)

    def _enriched_size(self, path: str) -> int | None:
        """The catalog only knows the size of originals. Asking rclone is slow: remember it."""
        with self._lock:
            if path in self._sizes:
                self._sizes.move_to_end(path)
                return self._sizes[path]
        try:
            stat = self.enriched.stat(path)
        except StorageError:
            return None
        if stat is None:
            return None
        with self._lock:
            self._sizes[path] = stat.size
            if len(self._sizes) > 10_000:
                self._sizes.popitem(last=False)
        return stat.size

    def read_original(self, file: MediaFile) -> bytes:
        """The whole file, for a thumbnail."""
        source = Source(self.primary, file.original, file.size, "") if file.original else None
        source = source or self.source(file)
        if source.size > _MAX_SOURCE_BYTES:
            raise StorageError("too large for a thumbnail")
        with source.open(0, source.size) as stream:
            return stream.read()


def render_thumbnail(data: bytes) -> bytes:
    """WebP of at most 400 pixels, upright. Raises ValueError if it is not an image."""
    try:
        with Image.open(io.BytesIO(data)) as image:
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
        for leftover in root.glob("*/*.part"):
            leftover.unlink(missing_ok=True)
        self._total = sum(size for _mtime, size, _path in self._entries())

    def _path(self, sha256: str) -> Path:
        if not _SHA_RE.fullmatch(sha256):
            raise ValueError("not a sha256")
        return self.root / sha256[:2] / f"{sha256}-{THUMB_PX}.webp"

    def _entries(self) -> list[tuple[int, int, Path]]:
        found = []
        for path in self.root.glob("*/*.webp"):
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
