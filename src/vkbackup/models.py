"""Small shared data types."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path


class Status(StrEnum):
    """Outcome of one attachment reference."""

    VERIFIED = "verified"  # stored, and read back with a matching sha256
    SPOOLED = "spooled"  # downloaded, waiting for upload (internal, resumable)
    RETRYABLE = "retryable"  # temporary failure; retried by the next run
    NOT_FOUND_OR_DENIED = "not_found_or_denied"
    AUTH_REQUIRED = "auth_required"  # needs `fetch --session`
    EXTERNAL = "external"  # hosted outside VK (for example a YouTube embed)
    UNSUPPORTED = "unsupported"
    NOT_A_FILE = "not_a_file"
    EXCLUDED = "excluded"  # skipped by a configured limit
    PLACEHOLDER = "placeholder"  # the export holds no link (stickers, forwards, calls)


#: Statuses that a plain re-run does not touch.
TERMINAL = frozenset(set(Status) - {Status.RETRYABLE, Status.SPOOLED})

CHAT_KINDS = ("dm", "self", "group", "community")
CATEGORIES = (
    "photo", "video", "doc", "voice", "audio", "sticker", "wall", "link",
    "forward", "call", "gift", "poll", "other",
)  # fmt: skip

MEDIA_KINDS = ("photo", "video", "audio", "other")
VIDEO_EXTS = frozenset({"mp4", "mov", "m4v", "webm", "mkv"})
_EXT_RE = re.compile(r"[a-z0-9]{1,8}")


def clean_ext(name: str | None, fallback: str = "bin") -> str:
    """Lower-case extension of ``name``, or ``fallback`` if there is no sane one."""
    if name and "." in name:
        ext = name.rsplit(".", 1)[1].lower()
        if _EXT_RE.fullmatch(ext):
            return "jpg" if ext == "jpeg" else ext
    return fallback


def media_kind(ext: str, media_type: str) -> str:
    """'photo', 'video', 'audio' or 'other'."""
    if media_type.startswith("image/"):
        return "photo"
    if media_type.startswith("video/") or ext in VIDEO_EXTS:
        return "video"
    if media_type.startswith("audio/"):
        return "audio"
    return "other"


@dataclass(frozen=True, slots=True)
class AttachmentRef:
    """One attachment reference, as handed to a resolver."""

    att_id: int
    peer_id: int
    msg_id: str
    ord: int
    type: str
    category: str
    url: str | None
    url_kind: str


@dataclass(slots=True)
class Outcome:
    """What a resolver found. ``path`` is set only when a file was downloaded."""

    status: Status
    path: Path | None = None
    ext: str = "bin"
    media_type: str = "application/octet-stream"
    http_status: int | None = None
    detail: str = ""

    @classmethod
    def downloaded(
        cls, path: Path, ext: str, media_type: str, http_status: int | None = 200
    ) -> Outcome:
        return cls(Status.SPOOLED, path, ext, media_type, http_status)


@dataclass(frozen=True, slots=True)
class Occurrence:
    """One place in the export where a stored file was posted."""

    att_id: int
    sha256: str
    peer_id: int
    msg_id: str
    ord: int
    ts_text: str | None
    ts_iso: str | None
    sender_id: int | None
    sender_name: str | None
    chat_title: str
    chat_kind: str

    @property
    def ref(self) -> str:
        """Stable reference into the export, independent of catalog row ids."""
        return f"vk:{self.peer_id}/{self.msg_id}/{self.ord}"


@dataclass(frozen=True, slots=True)
class StoredFile:
    """A file in the primary storage."""

    sha256: str
    size: int
    ext: str
    media_type: str
    capture_iso: str | None
    path: str


@dataclass(frozen=True, slots=True)
class MediaMeta:
    """Everything known about a file; input to sidecars and enrichers."""

    file: StoredFile
    primary: Occurrence
    occurrences: tuple[Occurrence, ...] = field(default=())

    @property
    def date_iso(self) -> str | None:
        """Camera capture time if the file has one, else the message send time."""
        return self.file.capture_iso or self.primary.ts_iso
