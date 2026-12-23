"""XMP packets, JPEG segments and capture times.

VK strips EXIF from photos, so the only date left is the time the message was sent. It is
labelled as such. A file that still has its own camera date (photos sent as documents)
keeps that date.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from lxml import etree
from PIL import Image

from vkbackup.errors import EnrichError
from vkbackup.models import MediaMeta, media_kind

VKB_NS = "https://github.com/eolonno/vk-backup-kit/ns/1.0/"
_NS = {
    "x": "adobe:ns:meta/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "exif": "http://ns.adobe.com/exif/1.0/",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "lr": "http://ns.adobe.com/lightroom/1.0/",
    "digiKam": "http://www.digikam.org/ns/1.0/",
    "vkb": VKB_NS,
}
_XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
_EXIF_HEADER = b"Exif\x00\x00"
_MAX_SEGMENT = 65533  # payload limit of one JPEG segment
_MAX_REFS = 100  # occurrences listed in a sidecar
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")

KIND_LABELS = {
    "dm": "DM", "self": "Saved Messages", "group": "Group", "community": "Community",
}  # fmt: skip
SENT_NOTE = "message send time (not capture time; VK strips camera metadata)"
CAMERA_NOTE = "capture time from the file's own metadata"

_EXIF_IFD = 0x8769
_DATETIME, _DATETIME_ORIGINAL, _DATETIME_DIGITIZED = 0x0132, 0x9003, 0x9004
_OFFSET, _OFFSET_ORIGINAL, _OFFSET_DIGITIZED = 0x9010, 0x9011, 0x9012


# -- XMP --------------------------------------------------------------------------------


def _q(name: str) -> str:
    prefix, local = name.split(":")
    return f"{{{_NS[prefix]}}}{local}"


def describe(meta: MediaMeta) -> str:
    """One readable line, shown as the description by photo managers."""
    occ = meta.primary
    kind = KIND_LABELS.get(occ.chat_kind, occ.chat_kind)
    chat = f"{kind}: {occ.chat_title}" if occ.chat_title != kind else kind
    sent = occ.ts_iso or occ.ts_text or "unknown time"
    return f"VK • {chat} • from {occ.sender_name or 'unknown sender'} • sent {sent} • {occ.ref}"


def build_xmp(meta: MediaMeta, *, all_occurrences: bool = True) -> bytes:
    """XMP packet for a sidecar, or for embedding with ``all_occurrences=False``."""
    occ = meta.primary
    kind = KIND_LABELS.get(occ.chat_kind, occ.chat_kind)
    root = etree.Element(_q("x:xmpmeta"), nsmap=_NS)
    desc = etree.SubElement(
        etree.SubElement(root, _q("rdf:RDF")), _q("rdf:Description"), {_q("rdf:about"): ""}
    )

    def add(name: str, value: object) -> None:
        if value not in (None, ""):
            etree.SubElement(desc, _q(name)).text = _CONTROL.sub("", str(value))

    def add_list(name: str, container: str, values: list[str], lang: bool = False) -> None:
        box = etree.SubElement(etree.SubElement(desc, _q(name)), _q(container))
        for value in values:
            item = etree.SubElement(box, _q("rdf:li"))
            item.text = _CONTROL.sub("", value)
            if lang:
                item.set("{http://www.w3.org/XML/1998/namespace}lang", "x-default")

    add_list("dc:description", "rdf:Alt", [describe(meta)], lang=True)
    add_list("dc:creator", "rdf:Seq", [occ.sender_name or "unknown sender"])
    add("exif:DateTimeOriginal", meta.date_iso)
    add("xmp:CreateDate", meta.date_iso)
    add("vkb:DateSource", CAMERA_NOTE if meta.file.capture_iso else SENT_NOTE)
    add("vkb:ArchiveRef", occ.ref)
    add("vkb:ChatTitle", occ.chat_title)
    add("vkb:ChatKind", kind)
    add("vkb:ChatId", occ.peer_id)
    add("vkb:SenderName", occ.sender_name)
    add("vkb:SenderId", occ.sender_id)
    add("vkb:MessageId", occ.msg_id)
    add("vkb:Ordinal", occ.ord)
    add("vkb:SentAt", occ.ts_iso)
    add("vkb:SentAtText", occ.ts_text)
    add("vkb:SourceSha256", meta.file.sha256)
    if all_occurrences:
        add("vkb:OccurrenceCount", len(meta.occurrences))
        add_list("vkb:Occurrences", "rdf:Bag", [o.ref for o in meta.occurrences[:_MAX_REFS]])
    chat = occ.chat_title.replace("/", "_").replace("|", "_")
    add_list("lr:hierarchicalSubject", "rdf:Bag", [f"VK|{kind}|{chat}"])
    add_list("digiKam:TagsList", "rdf:Bag", [f"VK/{kind}/{chat}"])

    body: bytes = etree.tostring(root, encoding="utf-8", pretty_print=True)
    return (
        b'<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        + body
        + b'<?xpacket end="w"?>\n'
    )


def read_xmp(packet: bytes) -> dict[str, str]:
    """Independent read-back: field name -> text (list items joined with '; ')."""
    try:
        root = etree.fromstring(packet)
    except etree.XMLSyntaxError as exc:
        raise EnrichError(f"invalid XMP: {exc}") from exc
    out = {}
    for element in root.iterfind(".//rdf:Description/*", _NS):
        items = element.findall(".//rdf:li", _NS)
        text = "; ".join(i.text or "" for i in items) if items else element.text or ""
        out[etree.QName(element).localname] = text
    return out


# -- JPEG -------------------------------------------------------------------------------


def _segments(data: bytes) -> Iterator[tuple[int, bytes]]:
    """(marker, payload) of the segments before the image data."""
    if data[:2] != b"\xff\xd8":
        raise EnrichError("not a JPEG file")
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            raise EnrichError("damaged JPEG segment structure")
        marker = data[pos + 1]
        if marker == 0xFF:  # padding
            pos += 1
            continue
        if marker in (0xDA, 0xD9):
            return
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = int.from_bytes(data[pos + 2 : pos + 4], "big")
        yield marker, data[pos + 4 : pos + 2 + length]
        pos += 2 + length


def _app1(data: bytes, header: bytes) -> bytes | None:
    return next(
        (p[len(header) :] for m, p in _segments(data) if m == 0xE1 and p.startswith(header)), None
    )


def jpeg_xmp(data: bytes) -> bytes | None:
    return _app1(data, _XMP_HEADER)


def jpeg_has_exif(data: bytes) -> bool:
    return _app1(data, _EXIF_HEADER) is not None


def _insert_app1(data: bytes, payload: bytes) -> bytes:
    if len(payload) > _MAX_SEGMENT:
        raise EnrichError("metadata does not fit into a JPEG segment")
    return data[:2] + b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload + data[2:]


def embed_xmp(data: bytes, xmp: bytes) -> bytes:
    if jpeg_xmp(data) is not None:
        raise EnrichError("the JPEG already has XMP")
    return _insert_app1(data, _XMP_HEADER + xmp)


def exif_datetime(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%Y:%m:%d %H:%M:%S")


def utc_offset(iso: str) -> str:
    """'+03:00', or an empty string for a time without an offset."""
    moment = datetime.fromisoformat(iso)
    return "" if moment.tzinfo is None else moment.isoformat()[-6:]


def embed_exif_date(data: bytes, iso: str) -> bytes:
    """Insert a minimal EXIF block with the date and UTC offset."""
    if jpeg_has_exif(data):
        raise EnrichError("the JPEG already has EXIF")
    local, offset = exif_datetime(iso), utc_offset(iso)
    ifd: dict[int, str] = {_DATETIME_ORIGINAL: local, _DATETIME_DIGITIZED: local}
    if offset:
        ifd |= {_OFFSET: offset, _OFFSET_ORIGINAL: offset, _OFFSET_DIGITIZED: offset}
    exif = Image.Exif()
    exif[_DATETIME] = local
    exif[_EXIF_IFD] = ifd
    payload = exif.tobytes()
    if not payload.startswith(_EXIF_HEADER):
        payload = _EXIF_HEADER + payload
    return _insert_app1(data, payload)


# -- capture time -----------------------------------------------------------------------


def _image_capture_time(path: Path) -> str | None:
    try:
        with Image.open(path) as image:
            ifd = image.getexif().get_ifd(_EXIF_IFD)
    except Exception:
        return None
    raw = str(ifd.get(_DATETIME_ORIGINAL) or ifd.get(_DATETIME_DIGITIZED) or "").strip("\x00 ")
    try:
        moment = datetime.strptime(raw, "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    offset = str(ifd.get(_OFFSET_ORIGINAL) or ifd.get(_OFFSET) or "").strip("\x00 ")
    if moment.year < 1980:
        return None
    return moment.isoformat() + (offset if re.fullmatch(r"[+-]\d\d:\d\d", offset) else "")


def probe_tags(path: Path) -> dict[str, str]:
    """Container tags reported by ffprobe, with lower-case names."""
    if shutil.which("ffprobe") is None:
        return {}
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json", str(path)],
        capture_output=True,
        check=False,
    )
    try:
        tags = json.loads(result.stdout or b"{}").get("format", {}).get("tags", {})
    except ValueError:
        return {}
    return {str(k).lower(): str(v) for k, v in tags.items()}


def capture_time(path: Path, ext: str, media_type: str, category: str) -> str | None:
    """Capture time recorded by the camera, as ISO 8601, if the file has one.

    For videos this is only trusted when they were sent as documents: VK re-encodes
    ordinary videos, and their container time is the time of that conversion.
    """
    kind = media_kind(ext, media_type)
    if kind == "photo":
        return _image_capture_time(path)
    if kind == "video" and category == "doc":
        try:
            moment = datetime.fromisoformat(probe_tags(path).get("creation_time", ""))
        except ValueError:
            return None
        return moment.isoformat(timespec="seconds") if moment.year >= 1980 else None
    return None
