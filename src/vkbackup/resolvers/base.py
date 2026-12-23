"""The resolver interface and helpers shared by resolvers."""

from __future__ import annotations

import http.cookiejar
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from PIL import Image

from vkbackup.config import Config
from vkbackup.models import AttachmentRef, Outcome, Status, clean_ext
from vkbackup.throttle import Fetched, PoliteClient, looks_like_html

_MAGIC = (
    (b"\xff\xd8\xff", "jpg", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "png", "image/png"),
    (b"GIF8", "gif", "image/gif"),
    (b"OggS", "ogg", "audio/ogg"),
    (b"ID3", "mp3", "audio/mpeg"),
    (b"\xff\xfb", "mp3", "audio/mpeg"),
    (b"%PDF-", "pdf", "application/pdf"),
    (b"\x1a\x45\xdf\xa3", "webm", "video/webm"),
)
_BRANDS = {
    b"qt  ": ("mov", "video/quicktime"),
    b"M4A ": ("m4a", "audio/mp4"),
    b"heic": ("heic", "image/heic"),
    b"mif1": ("heic", "image/heic"),
    b"avif": ("avif", "image/avif"),
}
_GENERIC_TYPES = ("", "application/octet-stream", "binary/octet-stream", "text/plain")


@dataclass(frozen=True, slots=True)
class ResolverContext:
    """What a resolver may use. All HTTP must go through the polite clients."""

    config: Config
    client: PoliteClient  # anonymous
    session_client: PoliteClient | None = None  # logged in; None without --session
    cookies: Sequence[http.cookiejar.Cookie] = ()

    @property
    def max_bytes(self) -> int:
        return self.config.fetch.max_file_mb * 1024 * 1024


class Resolver(ABC):
    """Handles some kinds of attachment references."""

    name: ClassVar[str]
    url_kinds: ClassVar[frozenset[str]]
    needs_session: ClassVar[bool] = False

    def __init__(self, ctx: ResolverContext) -> None:
        self.ctx = ctx

    @classmethod
    def matches(cls, ref: AttachmentRef) -> bool:
        return ref.url_kind in cls.url_kinds

    @abstractmethod
    def resolve(self, ref: AttachmentRef, workdir: Path) -> Outcome:
        """Download into ``workdir`` (empty, private to this call) or explain why not.

        Raise SafetyStop to end the whole run.
        """


def failure(got: Fetched) -> Outcome | None:
    """Outcome for an unsuccessful response, or None if it was a plain 200."""
    if got.status is None:
        return Outcome(Status.RETRYABLE, detail=got.error or "transport error")
    if got.too_large:
        return Outcome(Status.EXCLUDED, http_status=got.status, detail="over fetch.max_file_mb")
    if got.status == 200:
        return None
    if got.status in (400, 401, 403, 404, 410, 451):
        return Outcome(Status.NOT_FOUND_OR_DENIED, http_status=got.status)
    return Outcome(
        Status.RETRYABLE, http_status=got.status, detail=f"after {got.attempts} attempt(s)"
    )


def sniff(head: bytes) -> tuple[str, str] | None:
    """(extension, media type) from the first bytes."""
    for magic, ext, media_type in _MAGIC:
        if head.startswith(magic):
            return ext, media_type
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp", "image/webp"
    if head[4:8] == b"ftyp":
        return _BRANDS.get(head[8:12], ("mp4", "video/mp4"))
    return None


def inspect_file(
    path: Path, *, name: str | None = None, content_type: str = "", expect: str = ""
) -> Outcome:
    """Validate a download and determine its type.

    ``expect`` is 'image' or 'audio' when only that makes sense. Other files (documents)
    are accepted as they are, because the user may have sent anything; the only thing that
    is always refused is an HTML error page in place of a file.
    """
    with path.open("rb") as fh:
        head = fh.read(512)
    if not head:
        return Outcome(Status.NOT_A_FILE, detail="empty response")
    ext = clean_ext(name)
    if looks_like_html(head) and ext not in ("html", "htm", "xhtml", "svg", "xml"):
        return Outcome(Status.NOT_A_FILE, detail="HTML page instead of a file")
    found = sniff(head)
    if expect and (found is None or not found[1].startswith(expect)):
        return Outcome(Status.NOT_A_FILE, detail=f"not a valid {expect} file")
    if expect == "image":
        try:
            with Image.open(path) as image:
                image.load()
        except Image.DecompressionBombError:
            pass  # merely huge
        except Exception as exc:
            return Outcome(Status.NOT_A_FILE, detail=f"image does not decode: {type(exc).__name__}")
    if found and (expect or ext == "bin"):
        return Outcome.downloaded(path, *found)
    if found and content_type in _GENERIC_TYPES:
        content_type = found[1]
    return Outcome.downloaded(path, ext, content_type or "application/octet-stream")
