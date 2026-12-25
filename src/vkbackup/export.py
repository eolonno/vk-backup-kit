"""Reading a VK personal data export (ZIP archive or unpacked directory)."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import zipfile
import zlib
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from pathlib import Path
from types import TracebackType
from typing import Any
from urllib.parse import urlsplit

from lxml import etree
from lxml import html as lhtml

from vkbackup.errors import BadExportError, ExportError
from vkbackup.util import files_below

ENCODING = "cp1251"
GROUP_PEER_BASE = 2_000_000_000
_PAGE_RE = re.compile(r"^messages/(-?\d+)/messages(\d+)\.html$")

_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            "jan янв", "feb фев", "mar мар", "apr апр", "may май мая", "jun июн",
            "jul июл", "aug авг", "sep сен", "oct окт", "nov ноя", "dec дек",
        ),
        start=1,
    )
    for name in names.split()
}  # fmt: skip
_TIME = r"(?P<h>\d{1,2}):(?P<m>\d\d)(?::(?P<s>\d\d))?(?:\s*(?P<ap>am|pm))?"
_DATE = r"(?P<d>\d{1,2})\s+(?P<mon>[A-Za-zА-Яа-яё]{3,})\.?\s+(?P<y>\d{4})"
_TS_RES = (
    re.compile(rf"{_TIME}\s+on\s+{_DATE}", re.IGNORECASE),
    re.compile(rf"{_DATE}\s+(?:в|at)\s+{_TIME}", re.IGNORECASE),
)

_CDN_SUFFIXES = (
    ".userapi.com", ".vkuserphoto.ru", ".vkuserphoto.com", ".vkuser.net", ".vkuservideo.net",
    ".vkuseraudio.net", ".vk-cdn.net", ".vk-cdn.me", ".vk.me", ".mycdn.me",
)  # fmt: skip
_VK_HOST_RE = re.compile(r"^(?:[\w-]+\.)*(?:vk\.com|vk\.ru|vkvideo\.ru|vkontakte\.ru)$")
_MEDIA_PATH_RE = re.compile(r"\.(?:jpe?g|png|gif|webp|ogg|mp3|mp4|webm)$", re.IGNORECASE)
_SPACES_RE = re.compile(r"[ \t\r\n\f]+")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_PERSON_RE = re.compile(r"/(id|club|public|event)(\d+)/?$")
_OBJECT_RE = re.compile(r"(?:^/|[/=])(photo|video|clip|doc)-?\d+_\d+")

_CATEGORY_PATTERNS = (
    ("forward", r"attached message|forwarded|прикрепл\w+ сообщени|пересланн"),
    ("photo", r"^photo|^фото"),
    ("video", r"^video|^clip|^видео|^клип"),
    ("voice", r"^voice|^голосов"),
    ("audio", r"^audio|^аудио"),
    ("doc", r"^file|^document|^файл|^документ"),
    ("sticker", r"^sticker|^стикер"),
    ("wall", r"^wall|^post|на стене"),
    ("link", r"^link|^ссылка"),
    ("call", r"call|звонок"),
    ("gift", r"^gift|^подарок"),
    ("poll", r"^poll|^опрос"),
)


@dataclass(slots=True)
class Attachment:
    ord: int
    type: str  # description exactly as in the export, e.g. "Photo" or "2 attached messages"
    category: str
    url: str | None
    url_kind: str


@dataclass(slots=True)
class Message:
    peer_id: int
    msg_id: str
    ts_text: str | None
    ts_iso: str | None
    sender_id: int | None
    sender_name: str | None
    is_self: bool
    text: str = ""
    attachments: list[Attachment] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Owner:
    user_id: int
    name: str | None


# -- classification ---------------------------------------------------------------------


def categorize(type_text: str, url: str | None = None) -> str:
    """Normalise the export's attachment description (English or Russian)."""
    text = type_text.strip().lower()
    category = next((c for c, pat in _CATEGORY_PATTERNS if re.search(pat, text)), "other")
    if category in ("doc", "audio") and url:
        with suppress(ValueError):  # not a valid link
            if urlsplit(url).path.lower().endswith(".ogg"):
                return "voice"
    return category


def classify_url(url: str | None, category: str = "other") -> str:
    """direct | vk_photo | vk_video | vk_doc | vk_page | external | none."""
    if not url:
        return "none"
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return "external"
    if parts.scheme not in ("http", "https"):
        return "external"
    if _VK_HOST_RE.match(host):
        if match := _OBJECT_RE.search(f"{parts.path}?{parts.query}"):
            kind = "video" if match[1] == "clip" else match[1]
            return f"vk_{kind}"
        return "direct" if _MEDIA_PATH_RE.search(parts.path) else "vk_page"
    if category == "link":
        return "external"
    if host.endswith(_CDN_SUFFIXES):
        return "direct"
    if category in ("photo", "voice", "doc") and _MEDIA_PATH_RE.search(parts.path):
        return "direct"
    return "external"


def conversation_kind(peer_id: int, own_id: int) -> str:
    if peer_id == own_id:
        return "self"
    if peer_id >= GROUP_PEER_BASE:
        return "group"
    return "dm" if peer_id > 0 else "community"


def parse_timestamp(text: str, tz: tzinfo) -> tuple[str | None, str | None]:
    """(timestamp as written, ISO 8601 with offset) found in a message header."""
    for pattern in _TS_RES:
        if not (match := pattern.search(text)):
            continue
        month = _MONTHS.get(match["mon"][:3].lower())
        hour = int(match["h"])
        if match["ap"]:
            hour = hour % 12 + (12 if match["ap"].lower() == "pm" else 0)
        if month is None:
            return match[0], None
        try:
            moment = datetime(
                int(match["y"]), month, int(match["d"]),
                hour, int(match["m"]), int(match["s"] or 0), tzinfo=tz,
            )  # fmt: skip
        except ValueError:
            return match[0], None
        return match[0], moment.isoformat()
    return None, None


# -- sources ----------------------------------------------------------------------------


class ExportSource(ABC):
    """Uniform access to export files by their path inside the archive."""

    @abstractmethod
    def names(self) -> list[str]: ...

    @abstractmethod
    def read(self, name: str) -> bytes: ...

    def mtime(self, name: str) -> datetime | None:
        """Naive local time stored for the entry, if the container records one."""
        return None

    def close(self) -> None:
        return None

    def __enter__(self) -> ExportSource:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


#: Pages from VK are far smaller. A small file can unpack to more than fits into memory, and the
#: parser needs up to 75 times the size of a page.
_MAX_PAGE = 20_000_000


class ZipSource(ExportSource):
    def __init__(self, path: Path) -> None:
        self._zip = zipfile.ZipFile(path)

    def names(self) -> list[str]:
        return self._zip.namelist()

    def read(self, name: str) -> bytes:
        info = self._zip.getinfo(name)
        if info.header_offset < 0:  # reading it would look like a failing disk
            raise BadExportError("the export is damaged: its list of files is wrong")
        if info.file_size > _MAX_PAGE:
            raise BadExportError("the export has a page that is too large")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise BadExportError("the export has an unusual compression")  # without a limit below
        try:
            with self._zip.open(info) as page:  # with a limit, because the stated size can be false
                return page.read(_MAX_PAGE + 1)
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, UnicodeDecodeError) as exc:
            # RuntimeError: protected with a password, or an unknown compression. The errors
            # themselves can quote the name of a page, which has the number of a chat.
            locked = "password" in str(exc)
            reason = "it has a password" if locked else "a page cannot be unpacked"
            raise BadExportError(f"the export is damaged: {reason}") from exc

    def mtime(self, name: str) -> datetime | None:
        try:
            return datetime(*self._zip.getinfo(name).date_time)
        except ValueError:
            return None

    def close(self) -> None:
        self._zip.close()


class DirectorySource(ExportSource):
    def __init__(self, path: Path) -> None:
        self._root = path

    def names(self) -> list[str]:
        try:
            return [p.relative_to(self._root).as_posix() for p in files_below(self._root)]
        except OSError as exc:
            where = self._top_folder(exc.filename)
            raise ExportError(f"{where} of the export cannot be read: {exc.strerror}") from exc

    def _top_folder(self, path: str | None) -> str:
        """Only the first folder, because those below, or a number, can be a chat."""
        try:
            top = Path(path or "").relative_to(self._root).parts[0]
        except (ValueError, IndexError):
            return "a folder"
        return "a folder" if top.lstrip("-").isdigit() else f"the folder {top!r}"

    def read(self, name: str) -> bytes:
        try:
            return (self._root / name).read_bytes()
        except FileNotFoundError:
            raise KeyError(name) from None


Fingerprint = tuple[str, int, int]  # hash of the name, size, time of the last change


def fingerprint(path: Path) -> Fingerprint:
    """Tells one archive from another without reading it. The name itself may be private."""
    info = path.stat()
    return hashlib.sha256(os.fsencode(path.name)).hexdigest()[:16], info.st_size, info.st_mtime_ns


def open_export(path: Path) -> ExportSource:
    if path.is_dir():
        return DirectorySource(path)
    try:
        return ZipSource(path)
    except FileNotFoundError:
        raise ExportError(f"export not found: {path}") from None
    except (zipfile.BadZipFile, NotImplementedError, UnicodeDecodeError) as exc:
        # The last two: an unknown version of the format, or a broken file name
        reason = "a file name is damaged" if isinstance(exc, UnicodeDecodeError) else exc
        raise BadExportError(f"cannot open export {path}: {reason}") from exc
    except OSError as exc:
        raise ExportError(f"cannot open export {path}: {exc}") from exc


# -- parsing ----------------------------------------------------------------------------


def line_text(node: Any) -> str:
    return " ".join(node.text_content().split())


def message_text(node: Any) -> str:
    """Body of a message node: no header, no attachments, ``<br>`` as a line break."""
    return _body(node, None, node.find("div"))


def body_text(node: Any) -> str:
    """Everything in a node, in the same way."""
    return _body(node, node.text, None)


def _body(node: Any, lead: str | None, header: Any) -> str:
    parts: list[str] = []

    def add(text: str | None) -> None:
        if text:
            parts.append(_SPACES_RE.sub(" ", text))

    def walk(element: Any) -> None:
        if element.tag == "br":
            parts.append("\n")
        elif element.tag == "img":  # emoji may be pictures
            add(element.get("alt"))
        elif isinstance(element.tag, str) and element.get("class") != "attachment":
            block = element.tag in ("div", "p")
            if block and parts:
                parts.append("\n")
            add(element.text)
            for child in element:
                walk(child)
                add(child.tail)
            if block and parts and parts[-1] != "\n":
                parts.append("\n")

    add(lead)
    for child in node:
        if child is not header:
            walk(child)
        add(child.tail)
    lines = "".join(parts).split("\n")
    return _CONTROL_RE.sub("", "\n".join(line.strip(" ") for line in lines)).strip("\n")


def whole_number(text: str) -> int | None:
    """A whole number that the catalog can store. Python refuses to read very long ones."""
    if not re.fullmatch(r"-?[0-9]{1,19}", text):
        return None
    number = int(text)
    return number if abs(number) < 2**63 else None


def person_id(url: str) -> int | None:
    """Of a link to a person or, as a negative number, to a community."""
    match = _PERSON_RE.search(url)
    number = whole_number(match[2]) if match else None
    return -number if match and number is not None and match[1] != "id" else number


def _find(page: Any, path: str) -> Any:
    """Search a whole page. The parser gives up if it has too many elements.

    Texts are plain ones: the default kind knows its element, and so keeps the page in memory.
    """
    try:
        return page.xpath(path, smart_strings=False)
    except etree.XPathError as exc:
        raise BadExportError("the export has a page that cannot be read") from exc


class VkExport:
    """Parser for the HTML pages of one export."""

    def __init__(self, source: ExportSource, tz: tzinfo, owner_name: str = "") -> None:
        self.source = source
        self.tz = tz
        found = [(m, n) for n in source.names() if (m := _PAGE_RE.match(n))]
        self.pages = []
        for match, name in found:
            peer, page = whole_number(match[1]), whole_number(match[2])
            if peer is None or page is None:
                what = "chat" if peer is None else "page"
                raise BadExportError(f"the export has a {what} with an impossible number")
            self.pages.append((peer, page, name))
        self.pages.sort()
        if not self.pages:
            raise BadExportError(
                "no messages/<id>/messagesN.html pages found; is this a VK data export "
                "that includes messages?"
            )
        self.owner = Owner(self._owner_id(), owner_name or self._profile_name())

    def _html(self, name: str) -> Any:
        text = self.source.read(name).decode(ENCODING, errors="replace")
        try:
            return lhtml.document_fromstring(text)
        except (etree.ParserError, ValueError):  # an empty page
            return lhtml.document_fromstring("<html><body></body></html>")
        except etree.XMLSyntaxError as exc:
            raise BadExportError("the export has a page that cannot be read") from exc

    def items(self, name: str) -> list[Any]:
        """The entries of a page that is not a chat."""
        return list(_find(self._html(name), '//div[@class="item"]'))

    def _page_meta(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """The base64 JSON that VK embeds as <meta name="jd">."""
        for _peer, _page, name in self.pages[:20]:
            for content in _find(self._html(name), '//meta[@name="jd"]/@content'):
                try:
                    data = json.loads(base64.urlsafe_b64decode(content + "=" * (-len(content) % 4)))
                except (ValueError, binascii.Error, RecursionError):
                    continue
                if isinstance(data, dict):
                    yield name, data

    def _owner_id(self) -> int:
        for _name, data in self._page_meta():
            value = data.get("user_id")
            number = whole_number(str(value)) if isinstance(value, int | str) else None
            if number is not None and number > 0:
                return number
        raise BadExportError("cannot find the account id in the export (no usable 'jd' metadata)")

    def _profile_name(self) -> str | None:
        try:
            items = self.items("profile/page-info.html")
        except KeyError:
            return None
        for item in items:
            label = item.xpath('./div[@class="item__tertiary"]')
            if label and line_text(label[0]).lower() in ("full name", "полное имя"):
                values = item.xpath("./div[not(@class)]")
                if values and line_text(values[0]):
                    return line_text(values[0])
        return None

    def titles(self) -> dict[int, str]:
        """Chat titles from the message index; chats without one are absent."""
        try:
            page = self._html("messages/index-messages.html")
        except KeyError:
            return {}
        out: dict[int, str] = {}
        for link in _find(page, "//a[@href]"):
            match = re.match(r"^(-?\d+)/messages\d+\.html$", link.get("href").strip())
            peer = whole_number(match[1]) if match else None
            if peer is not None and line_text(link):
                out.setdefault(peer, line_text(link))
        return out

    def messages(self, name: str) -> list[Message]:
        """All messages on one page."""
        match = _PAGE_RE.match(name)
        if match is None:
            raise ValueError(f"not a message page: {name}")
        peer_id = int(match[1])
        nodes = _find(self._html(name), '//div[@class="message"][@data-id]')
        return [self._message(peer_id, node) for node in nodes]

    def _message(self, peer_id: int, node: Any) -> Message:
        header = node.find("div")
        ts_text = ts_iso = sender_name = None
        sender_id: int | None = None
        if header is not None:
            ts_text, ts_iso = parse_timestamp(line_text(header), self.tz)
            sender_id, sender_name = self._sender(header)
        message = Message(
            peer_id=peer_id,
            msg_id=node.get("data-id"),
            ts_text=ts_text,
            ts_iso=ts_iso,
            sender_id=sender_id,
            sender_name=sender_name,
            is_self=sender_id == self.owner.user_id,
            text=message_text(node),
        )
        for ordinal, att in enumerate(node.xpath('.//div[@class="attachment"]')):
            description = att.xpath('.//div[@class="attachment__description"]')
            type_text = line_text(description[0]) if description else ""
            url = next((u.strip() for u in att.xpath(".//a/@href") if u.strip()), None)
            category = categorize(type_text, url)
            message.attachments.append(
                Attachment(ordinal, type_text, category, url, classify_url(url, category))
            )
        return message

    def _sender(self, header: Any) -> tuple[int | None, str | None]:
        for link in header.xpath("./a[@href]"):
            if _PERSON_RE.search(link.get("href")):
                return person_id(link.get("href")), line_text(link) or None
        lead = (header.text or "").strip()
        first = lead.split(",")[0].strip()
        if first in ("You", "Вы"):  # how the export renders the owner's own messages
            return self.owner.user_id, self.owner.name or first
        return None, first or None


def infer_timezone(export: VkExport) -> str | None:
    """Guess the export's UTC offset, e.g. 'UTC+03:00'.

    Pages embed the generation time as a Unix timestamp, while ZIP entries carry the
    generating server's wall clock. Their difference is the offset.
    """
    for name, data in export._page_meta():
        mtime, current = export.source.mtime(name), data.get("time_current")
        if mtime is None or not isinstance(current, int | float) or mtime.year <= 1980:
            continue
        try:
            diff = mtime - datetime.fromtimestamp(current, UTC).replace(tzinfo=None)
        except (ValueError, OverflowError, OSError):  # damaged
            continue
        half_hours = round(diff / timedelta(minutes=30))
        if abs(half_hours) > 28:
            continue
        sign = "-" if half_hours < 0 else "+"
        hours, half = divmod(abs(half_hours), 2)
        return f"UTC{sign}{hours:02d}:{half * 30:02d}"
    return None
