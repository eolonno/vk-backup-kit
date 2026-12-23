"""Enrichers write a copy of a file with the metadata embedded. Originals stay untouched."""

from __future__ import annotations

import shutil
import subprocess
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

from vkbackup import plugins
from vkbackup.errors import EnrichError
from vkbackup.metadata import (
    build_xmp,
    describe,
    embed_exif_date,
    embed_xmp,
    exif_datetime,
    jpeg_has_exif,
    jpeg_xmp,
    probe_tags,
    read_xmp,
)
from vkbackup.models import MediaMeta


class Enricher(ABC):
    """Produces enriched copies for some file types."""

    name: ClassVar[str]
    version: ClassVar[int] = 1  # increase to have existing copies regenerated
    extensions: ClassVar[frozenset[str]]

    def supports(self, meta: MediaMeta) -> bool:
        return meta.file.ext in self.extensions

    def problem(self) -> str | None:
        """Why this enricher cannot run here (for example a missing tool), or None."""
        return None

    @abstractmethod
    def enrich(self, src: Path, dst: Path, meta: MediaMeta) -> None:
        """Write the copy to ``dst`` and check it; raise EnrichError on any problem."""


class JpegEnricher(Enricher):
    """EXIF date (only if the file has no EXIF) and XMP (only if it has no XMP)."""

    name = "jpeg"
    extensions: ClassVar[frozenset[str]] = frozenset({"jpg"})

    def enrich(self, src: Path, dst: Path, meta: MediaMeta) -> None:
        data = src.read_bytes()
        add_exif = meta.date_iso is not None and not jpeg_has_exif(data)
        add_xmp = jpeg_xmp(data) is None
        if add_exif and meta.date_iso:
            data = embed_exif_date(data, meta.date_iso)
        if add_xmp:
            data = embed_xmp(data, build_xmp(meta, all_occurrences=False))
        dst.write_bytes(data)
        self._check(dst, meta, add_exif, add_xmp)

    @staticmethod
    def _check(dst: Path, meta: MediaMeta, exif: bool, xmp: bool) -> None:
        from PIL import Image

        if xmp:
            fields = read_xmp(jpeg_xmp(dst.read_bytes()) or b"")
            if fields.get("SourceSha256") != meta.file.sha256:
                raise EnrichError("embedded XMP does not read back")
        if exif and meta.date_iso:
            with Image.open(dst) as image:
                written = image.getexif().get_ifd(0x8769).get(0x9003)
            if written != exif_datetime(meta.date_iso):
                raise EnrichError("embedded EXIF date does not read back")


class VideoEnricher(Enricher):
    """Container metadata through an ffmpeg stream copy (nothing is re-encoded)."""

    name = "video"
    _FORMATS: ClassVar[dict[str, str]] = {
        "mp4": "mp4", "m4v": "mp4", "mov": "mov", "webm": "webm", "mkv": "matroska",
    }  # fmt: skip
    extensions: ClassVar[frozenset[str]] = frozenset(_FORMATS)

    def problem(self) -> str | None:
        missing = [t for t in ("ffmpeg", "ffprobe") if shutil.which(t) is None]
        return f"{' and '.join(missing)} not found; install FFmpeg" if missing else None

    def enrich(self, src: Path, dst: Path, meta: MediaMeta) -> None:
        text = describe(meta)
        command = [
            "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src),
            "-map", "0", "-c", "copy", "-map_metadata", "0",
            "-metadata", f"comment={text}", "-metadata", f"description={text}",
        ]  # fmt: skip
        created = None
        if meta.date_iso:
            moment = datetime.fromisoformat(meta.date_iso)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=UTC)
            created = moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
            command += ["-metadata", f"creation_time={created}Z"]
        container = self._FORMATS[meta.file.ext]
        if container in ("mp4", "mov"):
            command += ["-movflags", "use_metadata_tags"]
        output = ["-f", container, str(dst)]
        result = subprocess.run([*command, *output], capture_output=True, check=False)
        if result.returncode != 0:
            # Timecode and similar data tracks cannot be copied into every container.
            result = subprocess.run([*command, "-dn", *output], capture_output=True, check=False)
        if result.returncode != 0:
            lines = result.stderr.decode(errors="replace").strip().splitlines()
            raise EnrichError(f"ffmpeg failed: {lines[-1][:200] if lines else 'no output'}")
        if created and not probe_tags(dst).get("creation_time", "").startswith(created):
            raise EnrichError("creation_time does not read back")


def load_enrichers() -> list[Enricher]:
    """Plugins first, so that they can take over a file type."""
    return [
        *(cls() for cls in plugins.load_all(plugins.ENRICHER_GROUP, Enricher)),  # type: ignore[type-abstract]
        JpegEnricher(),
        VideoEnricher(),
    ]
