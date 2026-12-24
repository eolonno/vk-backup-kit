"""The viewer, tested over HTTP against a real server on a free port."""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import http.client
import io
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from PIL import EpsImagePlugin, Image

from tests import fake_export as fx
from tests.conftest import CDN, jpeg
from tests.fake_export import Msg
from vkbackup.catalog import Catalog
from vkbackup.errors import ConfigError, VkBackupError
from vkbackup.indexer import index_export
from vkbackup.models import Status
from vkbackup.storage import create_backends
from vkbackup.viewer import media, queries
from vkbackup.viewer.login import LoginGuard, client_key
from vkbackup.viewer.media import (
    BusyError,
    MediaStore,
    RangeError,
    Slots,
    ThumbCache,
    parse_range,
    render_thumbnail,
)
from vkbackup.viewer.queries import Queries, link, reason, search_expression, snippet
from vkbackup.viewer.server import ViewerServer

XSS = "<script>alert(1)</script><img src=x onerror=alert(2)>"
VIDEO = bytes(range(256)) * 4000
PHOTOS = {"red": jpeg("red"), "blue": jpeg("blue")}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stamp(number: int) -> str:
    """One message per hour, as VK writes the time."""
    moment = datetime(2020, 3, 1, 12) + timedelta(hours=number)
    return f"{moment:%I:%M:%S} {moment:%p} on {moment.day} {moment:%b %Y}".lower()


@dataclass
class Reply:
    status: int
    headers: http.client.HTTPMessage
    body: bytes

    @property
    def json(self) -> Any:
        return json.loads(self.body)


@dataclass
class Client:
    port: int

    def request(self, method: str, path: str, **headers: str) -> Reply:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(
                method, path, headers={k.replace("_", "-"): v for k, v in headers.items()}
            )
            response = connection.getresponse()
            return Reply(response.status, response.headers, response.read())
        finally:
            connection.close()

    def get(self, path: str, **headers: str) -> Reply:
        return self.request("GET", path, **headers)

    def json(self, path: str) -> Any:
        reply = self.get(path)
        assert reply.status == 200, reply.body
        return reply.json


@contextmanager
def serving(cfg) -> Iterator[Client]:
    cfg = dataclasses.replace(cfg, viewer=dataclasses.replace(cfg.viewer, port=0))
    with ViewerServer(cfg) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield Client(server.server_port)
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def chats() -> dict[int, tuple[str, list[Msg]]]:
    many = [Msg(100 + i, stamp(i), text=f"message {i}") for i in range(130)]
    many[7].text = "Купили ёлку, встречаемся завтра"
    many[60].text = "Завтра едем за ЁЛКОЙ? 🎄"
    many[61].text = XSS.replace("<", "&lt;").replace(">", "&gt;")
    many[120].attachments = [
        ("Photo", f"{CDN}/red.jpg?sign=S"),
        ("Video", "https://vk.com/video1_1"),
        ("Photo", f"{CDN}/blue.jpg?sign=S"),
        ("File", "https://vk.com/doc1_2?hash=x"),
        ("Photo", "https://vk.com/photo1_3"),
        ("Video", "https://vk.com/video1_4"),
        ("2 attached messages", None),
        ("Sticker", None),
        ("Photo", "https://vk.com/photo1_9"),
    ]
    return {
        fx.ALICE: ("Alice Example", many),
        fx.OWNER: ("Saved Messages", [Msg(5, stamp(-50), sender=None, text="note")]),
        fx.TEAM: (XSS.replace("<", "&lt;"), [Msg(6, stamp(900), text="hi")]),
    }


@pytest.fixture
def cfg(tmp_path, make_config, chats):
    """An indexed export with media in a local backend."""
    fx.build(tmp_path / "Archive.zip", chats)
    cfg = make_config()
    catalog = Catalog(cfg.state.dir / "catalog.sqlite")
    index_export(cfg, catalog)
    ids = dict(
        catalog.db.execute("SELECT ord, att_id FROM attachments WHERE msg_id = '220'").fetchall()
    )
    store(cfg, catalog, ids[0], PHOTOS["red"], "jpg", "image/jpeg")
    store(cfg, catalog, ids[1], VIDEO, "mp4", "video/mp4")
    store(cfg, catalog, ids[2], PHOTOS["blue"], "jpg", "image/jpeg")
    store(cfg, catalog, ids[3], b"<script>alert(1)</script>", "html", "text/html")
    catalog.record(
        ids[4], Status.NOT_FOUND_OR_DENIED, "r", detail="VK API error 200: access to album denied"
    )
    catalog.record(ids[5], Status.EXTERNAL, "r", detail="youtube:dQw4w9WgXcQ")
    catalog.record(ids[6], Status.PLACEHOLDER, "r", detail="the export contains no link")
    catalog.record(ids[7], Status.PLACEHOLDER, "r", detail="the export contains no link")
    catalog.commit()
    catalog.close()
    return cfg


def store(cfg, catalog: Catalog, att_id: int, data: bytes, ext: str, media_type: str) -> None:
    backend = create_backends(cfg)[0]
    digest = sha(data)
    path = f"objects/{digest}.{ext}"
    backend.put_stream(io.BytesIO(data), path, len(data))
    catalog.add_file(digest, len(data), ext, media_type, None)
    catalog.record(att_id, Status.SPOOLED, "r", sha256=digest)
    catalog.mark_stored(digest, backend.identity, path)


@pytest.fixture
def client(cfg) -> Iterator[Client]:
    with serving(cfg) as c:
        yield c


def ids(page: dict[str, Any]) -> list[int]:
    return [int(m["id"]) for m in page["messages"]]


# -- pages and API ----------------------------------------------------------------------


def test_smoke(client):
    page = client.get("/")
    assert page.status == 200 and page.headers["Content-Type"].startswith("text/html")
    for asset in re.findall(rb'(?:src|href)="(static/[^"]+)"', page.body):
        assert client.get("/" + asset.decode()).status == 200
    assert client.get("/healthz").json == {"status": "ok"}
    assert client.json("/api/chats")["chats"]
    assert client.get(f"/media/{sha(PHOTOS['red'])}").body == PHOTOS["red"]


def test_fonts_come_from_the_viewer(client):
    style = client.get("/static/style.css").body.decode()
    fonts = re.findall(r'url\("([^"]+)"\)', style)
    assert fonts and "font-src 'self'" in client.get("/").headers["Content-Security-Policy"]
    for font in fonts:
        reply = client.get(f"/static/{font}")
        assert reply.status == 200 and reply.headers["Content-Type"] == "font/woff2"


def test_chat_list(client):
    data = client.json("/api/chats")
    assert data["has_text"] is True and data["page_size"] == 50
    team, alice, own = data["chats"]  # by the date of the last message
    assert alice == {
        "id": fx.ALICE, "title": "Alice Example", "kind": "dm", "messages": 130, "media": 4,
        "last_ts": alice["last_ts"], "last_date": "2020-03-06",
    }  # fmt: skip
    assert (team["kind"], own["kind"]) == ("group", "self")


def test_paging_covers_every_message_once(client):
    url = f"/api/chats/{fx.ALICE}/messages?limit=40"
    page = client.json(url)
    assert ids(page) == list(range(190, 230)) and page["older"] and not page["newer"]
    seen = ids(page)
    while page["older"]:
        page = client.json(f"{url}&before={seen[0]}")
        assert page["newer"]
        seen = ids(page) + seen
    assert seen == list(range(100, 230))
    forward = client.json(f"{url}&around=100")
    seen = ids(forward)
    while forward["newer"]:
        forward = client.json(f"{url}&after={seen[-1]}")
        seen += ids(forward)
    assert seen == list(range(100, 230))


def test_messages_of_the_same_second_are_paged_by_number(cfg, tmp_path, make_config):
    same = [Msg(i, stamp(0)) for i in (9, 10, 11, 100, 101)]
    fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", same)})
    catalog = Catalog(tmp_path / "other" / "catalog.sqlite")
    index_export(make_config(), catalog)
    catalog.close()
    with serving(make_config(state={"dir": str(tmp_path / "other")})) as client:
        url = f"/api/chats/{fx.ALICE}/messages?limit=2"
        assert ids(client.json(url)) == [100, 101]
        assert ids(client.json(f"{url}&before=100")) == [10, 11]
        assert ids(client.json(f"{url}&after=9")) == [10, 11]


def test_around_and_date(client):
    page = client.json(f"/api/chats/{fx.ALICE}/messages?around=160&limit=30")
    assert ids(page) == list(range(150, 180)) and page["older"] and page["newer"]
    page = client.json(f"/api/chats/{fx.ALICE}/messages?date=2020-03-03&limit=30")
    target = next(m for m in page["messages"] if m["id"] == page["target"])
    assert (target["date"], target["time"]) == ("2020-03-03", "00:00")
    assert ids(page)[0] == int(target["id"]) - 10
    assert client.json(f"/api/chats/{fx.ALICE}/messages?date=2030-01-01")["target"] is None


def test_paging_does_not_scan(cfg):
    db = sqlite3.connect(cfg.state.dir / "catalog.sqlite")
    plan = db.execute(
        "EXPLAIN QUERY PLAN SELECT msg_id FROM messages WHERE peer_id = 1"
        " AND (ts, seq, msg_id) < (5, 5, '5') ORDER BY ts DESC, seq DESC, msg_id DESC LIMIT 9"
    ).fetchall()
    db.close()
    assert len(plan) == 1 and "idx_messages_time (peer_id=? AND (ts,seq" in plan[0][3]


def test_gallery_reads_messages_in_order(cfg):
    """Starting from the results of all chats would take minutes in a large catalog."""
    catalog = Catalog.open_readonly(cfg.state.dir / "catalog.sqlite")
    statements: list[str] = []
    catalog.db.set_trace_callback(statements.append)
    Queries(catalog, UTC).media(fx.ALICE, 10)
    catalog.db.set_trace_callback(None)
    query = next(s for s in statements if "CROSS JOIN" in s)
    plan = [row[3] for row in catalog.db.execute(f"EXPLAIN QUERY PLAN {query}")]
    catalog.close()
    loops = [step.split()[1] for step in plan if step.startswith(("SEARCH", "SCAN"))]
    assert loops == ["m", "a", "r", "f"]


def test_message_with_attachments(client):
    page = client.json(f"/api/chats/{fx.ALICE}/messages?around=220")
    message = next(m for m in page["messages"] if m["id"] == "220")
    assert message["sender"] == "Alice Example" and message["own"] is False
    assert (message["date"], message["time"]) == ("2020-03-06", "12:00")
    items = message["attachments"]
    assert [a["ord"] for a in items] == list(range(9))
    assert [a["file"]["kind"] if a["file"] else a["reason"] for a in items] == [
        "photo", "video", "photo", "other",
        "In a private album",
        "Hosted outside VK, not part of the backup",
        "The export does not include the contents of attached messages",
        "The export does not include stickers",
        "Not downloaded yet",
    ]  # fmt: skip
    digest = sha(PHOTOS["red"])
    assert items[0]["file"] == {
        "kind": "photo", "size": len(PHOTOS["red"]), "ext": "jpg",
        "name": f"photo_2020-03-06_{digest[:8]}.jpg",
        "url": f"media/{digest}", "thumb": f"thumb/{digest}",
    }  # fmt: skip
    assert items[5]["link"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert items[4]["link"] == "https://vk.com/photo1_3" and items[0]["link"] is None


def test_own_messages(client):
    (message,) = client.json(f"/api/chats/{fx.OWNER}/messages")["messages"]
    assert message["own"] is True and message["text"] == "note"


def test_gallery(client):
    url = f"/api/chats/{fx.ALICE}/media"
    items = client.json(url)["items"]
    assert [a["ord"] for a in items] == [2, 1, 0]  # newest first
    assert items[0]["message"]["id"] == "220"
    assert [a["ord"] for a in client.json(f"{url}?kind=video")["items"]] == [1]
    first = client.json(f"{url}?limit=1")
    assert first["more"] and first["items"][0]["ord"] == 2
    cursor = first["items"][0]["id"]
    assert [a["ord"] for a in client.json(f"{url}?before={cursor}")["items"]] == [1, 0]
    last = items[-1]["id"]
    newer = client.json(f"{url}?after={last}&limit=1")
    assert [a["ord"] for a in newer["items"]] == [1] and newer["more"]


def test_stats(client):
    data = client.json("/api/stats")
    assert data["totals"]["messages"] == 132 and data["totals"]["files"] == 4
    assert data["statuses"]["verified"] == 4 and data["statuses"]["pending"] == 1
    assert {"category": "photo", "total": 4, "stored": 2} in data["categories"]
    assert data["chats"][0]["title"] == "Alice Example"
    assert data["chats"][0]["bytes"] == data["totals"]["bytes"]


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/nothing", 404),
        ("/api/chats/999/messages", 404),
        ("/api/chats/x/messages", 404),
        (f"/api/chats/{fx.ALICE}/messages?before=99999", 404),
        (f"/api/chats/{fx.ALICE}/messages?before=1&after=1", 400),
        (f"/api/chats/{fx.ALICE}/messages?date=yesterday", 400),
        (f"/api/chats/{fx.ALICE}/messages?limit=ten", 400),
        (f"/api/chats/{fx.ALICE}/media?kind=doc", 400),
        (f"/api/chats/{fx.ALICE}/media?before=99999", 404),
        ("/api/search?q=" + "x" * 201, 400),
        ("/media/" + "0" * 64, 404),
        ("/thumb/" + "0" * 64, 404),
    ],
)
def test_errors_are_json(client, path, status):
    reply = client.get(path)
    assert reply.status == status and reply.json["error"]


def test_page_size_is_bounded(client, monkeypatch):
    monkeypatch.setattr(queries, "MAX_PAGE", 40)
    assert len(ids(client.json(f"/api/chats/{fx.ALICE}/messages?limit=100000"))) == 40
    monkeypatch.undo()
    assert len(ids(client.json(f"/api/chats/{fx.ALICE}/messages?limit=100000"))) == 130
    assert len(ids(client.json(f"/api/chats/{fx.ALICE}/messages?limit=-5"))) == 1


# -- search -----------------------------------------------------------------------------


def search(client: Client, text: str, extra: str = "") -> dict[str, Any]:
    return client.json(f"/api/search?q={quote(text)}{extra}")


def test_cyrillic_search(client):
    found = search(client, "елк завтра")["results"]
    assert [r["message"]["id"] for r in found] == ["160", "107"]  # newest first
    assert found[1]["chat"] == {"id": fx.ALICE, "title": "Alice Example", "kind": "dm"}
    assert found[1]["snippet"] == [
        ["Купили ", False], ["ёлку", True], [", встречаемся ", False], ["завтра", True],
    ]  # fmt: skip
    assert len(search(client, "ЁЛКОЙ")["results"]) == 1
    assert len(search(client, '"едем за"')["results"]) == 1
    assert not search(client, '"за едем"')["results"]


def test_search_pages_and_limits_to_a_chat(client):
    seen, cursor = [], ""
    while True:
        page = search(client, "message", f"&limit=50{cursor}")
        seen += [int(r["message"]["id"]) for r in page["results"]]
        if page["next"] is None:
            break
        cursor = f"&before={page['next']}"
    assert len(seen) == 127 and seen == sorted(set(seen), reverse=True)
    assert not search(client, "message", f"&chat={fx.TEAM}")["results"]


@pytest.mark.parametrize(
    "text", ["", "   ", '"', "*", "a OR", "NEAR(", "text:", "^x", "-", "'", "🎄", "a\x00b", '""']
)
def test_search_syntax_never_fails(client, text):
    assert "results" in search(client, text)


def test_search_expression():
    assert search_expression("при вет") == '"при"* "вет"*'
    assert search_expression('a "Ёж идет" b') == '"a"* "Еж идет" "b"*'
    assert search_expression("--- 🎄") == ""


def test_snippet_of_a_long_text():
    text = "слово " * 100 + "ёж " + "слово " * 100
    marked = text.replace("ёж", "\x02еж\x03")
    parts = snippet(text, marked)
    assert ("ёж", True) in parts and parts[0] == ("…", False) and parts[-1][0].endswith("…")
    assert sum(len(p) for p, _ in parts) < 170
    assert snippet("plain", "plain") == [("plain", False)]


# -- media ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "start", "end"),
    [("bytes=0-99", 0, 99), ("bytes=1000-", 1000, None), ("bytes=-10", -10, None),
     ("bytes=1023990-9999999", 1023990, None)],
)  # fmt: skip
def test_range_requests(client, header, start, end):
    reply = client.get(f"/media/{sha(VIDEO)}", Range=header)
    expected = VIDEO[start:] if end is None else VIDEO[start : end + 1]
    first = start % len(VIDEO)
    assert reply.status == 206 and reply.body == expected
    assert (
        reply.headers["Content-Range"] == f"bytes {first}-{first + len(expected) - 1}/{len(VIDEO)}"
    )
    assert int(reply.headers["Content-Length"]) == len(expected)


def test_range_outside_the_file(client):
    reply = client.get(f"/media/{sha(VIDEO)}", Range=f"bytes={len(VIDEO)}-")
    assert reply.status == 416 and reply.headers["Content-Range"] == f"bytes */{len(VIDEO)}"


@pytest.mark.parametrize("header", ["bytes=5-1", "lines=1-2", "bytes=1-2,5-6", "bytes=-", "x"])
def test_unusable_ranges_are_ignored(header):
    assert parse_range(header, 100) is None


def test_range_edges():
    assert parse_range("bytes=-500", 100) == (0, 100)
    for header, size in (("bytes=-0", 100), ("bytes=0-", 0)):
        with pytest.raises(RangeError):
            parse_range(header, size)


def test_media_headers(client):
    digest = sha(VIDEO)
    reply = client.request("HEAD", f"/media/{digest}")
    assert reply.status == 200 and reply.body == b""
    assert int(reply.headers["Content-Length"]) == len(VIDEO)
    assert reply.headers["Content-Type"] == "video/mp4"
    assert reply.headers["ETag"] == f'"{digest}"' and "immutable" in reply.headers["Cache-Control"]
    assert reply.headers["Accept-Ranges"] == "bytes"
    assert reply.headers["Content-Disposition"] == f'inline; filename="{digest[:16]}.mp4"'
    assert client.get(f"/media/{digest}", If_None_Match=f'"{digest}"').status == 304
    changed = client.get(f"/media/{digest}", Range="bytes=0-1", If_Range='"other"')
    assert changed.status == 200 and len(changed.body) == len(VIDEO)


def test_active_content_is_only_offered_as_a_download(client):
    reply = client.get(f"/media/{sha(b'<script>alert(1)</script>')}")
    assert reply.headers["Content-Type"] == "application/octet-stream"
    assert reply.headers["Content-Disposition"].startswith("attachment;")
    assert "sandbox" in reply.headers["Content-Security-Policy"]


def test_enriched_copies_are_preferred(cfg):
    digest, copy = sha(PHOTOS["red"]), jpeg("green")
    backend = create_backends(cfg)[1]
    backend.put_stream(io.BytesIO(copy), "enriched/a.jpg", len(copy))
    catalog = Catalog(cfg.state.dir / "catalog.sqlite")
    catalog.set_enriched(backend.identity, "enriched/a.jpg", digest, sha(copy), "d")
    catalog.set_enriched(backend.identity, "enriched/gone.jpg", sha(PHOTOS["blue"]), "x", "d")
    catalog.commit()
    catalog.close()
    with serving(cfg) as client:
        reply = client.get(f"/media/{digest}")
        assert reply.body == copy and reply.headers["ETag"] == f'"{sha(copy)}"'
        assert client.get(f"/media/{sha(PHOTOS['blue'])}").body == PHOTOS["blue"]
    original = dataclasses.replace(cfg.viewer, prefer_enriched=False)
    with serving(dataclasses.replace(cfg, viewer=original)) as client:
        assert client.get(f"/media/{digest}").body == PHOTOS["red"]


def test_files_of_the_configured_storage_are_preferred(cfg):
    digest = sha(PHOTOS["red"])
    catalog = Catalog(cfg.state.dir / "catalog.sqlite")
    catalog.mark_stored(digest, "aaa", "objects/gone-1.jpg")
    catalog.db.execute("UPDATE stored SET backend = 'mine' WHERE backend LIKE 'local:%'")
    catalog.mark_stored(digest, "zzz", "objects/gone-2.jpg")
    catalog.commit()
    catalog.close()
    named = dataclasses.replace(cfg, storage=dataclasses.replace(cfg.storage, id="mine"))
    with serving(named) as client:
        assert client.get(f"/media/{digest}").body == PHOTOS["red"]


def test_copies_of_the_configured_storage_are_preferred(cfg):
    digest = sha(PHOTOS["red"])
    options = {"path": str(cfg.state.dir.parent / "copies")}
    copies = dataclasses.replace(cfg.enriched, backend="local", id="mine", options=options)
    named = dataclasses.replace(cfg, enriched=copies)
    wanted = jpeg("green")
    create_backends(named)[1].put_stream(io.BytesIO(wanted), "z.jpg", len(wanted))
    catalog = Catalog(cfg.state.dir / "catalog.sqlite")
    catalog.db.execute("DELETE FROM enriched")
    for backend, path in (("aaa", "a.jpg"), ("mine", "z.jpg"), ("zzz", "b.jpg")):
        catalog.db.execute(
            "INSERT INTO enriched(backend, path, sha256) VALUES(?, ?, ?)", (backend, path, digest)
        )
    catalog.commit()
    catalog.close()
    with serving(named) as client:
        assert client.get(f"/media/{digest}").body == wanted


def test_a_rewritten_copy_is_served_whole(cfg):
    digest = sha(PHOTOS["red"])
    backend = create_backends(cfg)[1]
    with serving(cfg) as client:
        for copy in (jpeg("green"), jpeg("green") + b"longer" * 50):
            backend.put_stream(io.BytesIO(copy), "enriched/a.jpg", len(copy))
            catalog = Catalog(cfg.state.dir / "catalog.sqlite")
            catalog.set_enriched(backend.identity, "enriched/a.jpg", digest, sha(copy), "d")
            catalog.commit()
            catalog.close()
            assert client.get(f"/media/{digest}").body == copy


def test_media_through_rclone(cfg, make_config, fake_rclone):
    """The same relative paths on another backend, as after moving the backup."""
    local = Path(cfg.storage.options["path"])
    local = local if local.is_absolute() else cfg.base_dir / local
    local.rename(fake_rclone.root / "VK")
    options = {"remote": "fake:VK", "binary": fake_rclone.binary}
    storage = {"backend": "rclone", "options": options}
    with serving(make_config(storage=storage, enriched={"options": {}})) as client:
        reply = client.get(f"/media/{sha(VIDEO)}", Range="bytes=500-1499")
        assert reply.status == 206 and reply.body == VIDEO[500:1500]
        assert fake_rclone.calls()[-1][:5] == ["cat", "--offset", "500", "--count", "1000"]
        assert client.get(f"/thumb/{sha(PHOTOS['red'])}").status == 200


def test_missing_files_are_reported(cfg):
    for path in (cfg.base_dir / "backup").rglob("*.mp4"):
        path.unlink()
    with serving(cfg) as client:
        reply = client.get(f"/media/{sha(VIDEO)}")
        assert reply.status == 502 and "backup" not in reply.json["error"]


# -- thumbnails -------------------------------------------------------------------------


def test_thumbnail(client, cfg):
    digest = sha(PHOTOS["red"])
    reply = client.get(f"/thumb/{digest}")
    assert reply.status == 200 and reply.headers["Content-Type"] == "image/webp"
    with Image.open(io.BytesIO(reply.body)) as image:
        assert image.format == "WEBP" and image.size == (16, 12)
    cached = cfg.state.dir / "viewer-cache" / digest[:2] / f"{digest}-400.webp"
    assert cached.read_bytes() == reply.body
    cached.write_bytes(b"from the cache")
    assert client.get(f"/thumb/{digest}").body == b"from the cache"
    assert client.get(f"/thumb/{sha(VIDEO)}").status == 404


def test_thumbnails_are_small_and_upright():
    exif = Image.Exif()
    exif[0x0112] = 6  # turned by 90 degrees
    buffer = io.BytesIO()
    Image.new("RGB", (1600, 800), "red").save(buffer, "JPEG", exif=exif)
    with Image.open(io.BytesIO(render_thumbnail(buffer.getvalue()))) as image:
        assert image.size == (200, 400)
    with pytest.raises(ValueError, match="not a readable image"):
        render_thumbnail(b"no image")


def test_thumbnails_of_common_formats_only(tmp_path, monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (16, 12), "red").save(buffer, "EPS")  # Pillow would start Ghostscript
    called = tmp_path / "called"
    (tmp_path / "gs").write_text(f"#!/bin/sh\ntouch '{called}'\n")
    (tmp_path / "gs").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(EpsImagePlugin, "gs_binary", None)
    with pytest.raises(ValueError, match="not a readable image"):
        render_thumbnail(buffer.getvalue())
    assert not called.exists()


def test_thumbnail_cache_leaves_other_files_alone(tmp_path):
    names = ("2019/movie.part", "2019/holiday.webp", "ab/holiday.webp", "ab/movie.part")
    for name in names:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes(b"x" * 500)
    own = tmp_path / "ab" / f"{'0' * 32}.part"
    own.touch()
    cache = ThumbCache(tmp_path, 100)
    for i in range(3):
        cache.put(f"{i:064x}", b"x" * 90)
    assert all((tmp_path / name).exists() for name in names) and not own.exists()


def test_busy_remote(cfg, make_config, fake_rclone, monkeypatch):
    options = {"remote": "fake:VK", "binary": fake_rclone.binary}
    store = MediaStore(
        *create_backends(make_config(storage={"backend": "rclone", "options": options})), True
    )
    slots = Slots(1, wait_s=0.05)
    with slots.use(store.primary, "a"), pytest.raises(BusyError), slots.use(store.primary, "b"):
        pass
    with slots.use(store.primary, "a"):
        pass


def test_too_many_transfers_are_refused(cfg, make_config, fake_rclone, monkeypatch):
    monkeypatch.setattr(media, "Slots", lambda _count: Slots(0, wait_s=0.05))
    options = {"remote": "fake:VK", "binary": fake_rclone.binary}
    storage = {"backend": "rclone", "options": options}
    with serving(make_config(storage=storage, enriched={"options": {}})) as client:
        for path in (f"/media/{sha(VIDEO)}", f"/thumb/{sha(PHOTOS['red'])}"):
            # The files are not there, but nobody has looked: there is no free place.
            reply = client.get(path)
            assert reply.status == 503 and reply.headers["Retry-After"] == "10"
    assert not [call for call in fake_rclone.calls() if call[0] == "cat"]


def test_thumbnail_cache_is_bounded(tmp_path):
    cache = ThumbCache(tmp_path, 1000)
    names = [f"{i:064x}" for i in range(12)]
    for age, name in enumerate(names[:10]):
        cache.put(name, b"x" * 100)
        os.utime(cache._path(name), (1000 + age, 1000 + age))
    assert cache.get(names[0])  # used just now, so it stays
    cache.put(names[10], b"x" * 100)
    left = [n for n in names if cache.get(n)]
    assert names[0] in left and names[1] not in left and names[10] in left
    assert sum(p.stat().st_size for p in tmp_path.rglob("*.webp")) <= 1000
    assert ThumbCache(tmp_path, 1000)._total == cache._total


@pytest.mark.parametrize(
    "name", ["../../../etc/passwd", "..%2f..%2fetc%2fpasswd", "A" * 64, "0" * 63, "0" * 64 + "/.."]
)
def test_path_traversal(client, tmp_path, name):
    for base in ("/thumb/", "/media/", "/static/"):
        assert client.get(base + name).status == 404
    with pytest.raises(ValueError, match="sha256"):
        ThumbCache(tmp_path / "t", 1).put(name, b"")


# -- security ---------------------------------------------------------------------------


def test_everything_has_a_strict_policy(client):
    for path in ("/", "/api/chats", "/static/app.js", "/nothing"):
        headers = client.get(path).headers
        policy = headers["Content-Security-Policy"]
        assert "default-src 'none'" in policy and "unsafe" not in policy
        assert headers["X-Content-Type-Options"] == "nosniff"


def test_html_from_the_backup_stays_data(client):
    """The API sends JSON that is never sniffed as HTML; the page inserts text nodes only."""
    reply = client.get(f"/api/chats/{fx.ALICE}/messages?around=161")
    assert reply.headers["Content-Type"] == "application/json; charset=utf-8"
    assert next(m for m in reply.json["messages"] if m["id"] == "161")["text"] == XSS
    assert client.json("/api/chats")["chats"][0]["title"].startswith("<script>")
    page = client.get("/").body.decode()
    assert "<script>" not in page and not re.search(r"\son\w+=|style=|javascript:", page)
    script = client.get("/static/app.js").body.decode()
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert sink not in script


def test_links_are_limited_to_web_pages():
    assert link("javascript:alert(1)", "external", "") is None
    assert link("https://a.userapi.com/x.jpg?sign=1", "direct", "") is None
    assert link("https://example.org/x", "external", "") == "https://example.org/x"
    assert link("http://[broken", "external", "") is None


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_read_only(client, method):
    reply = client.request(method, "/api/chats")
    assert reply.status == 405 and reply.headers["Allow"] == "GET, HEAD"


def test_the_catalog_is_not_changed(cfg):
    path = cfg.state.dir / "catalog.sqlite"
    before = path.read_bytes()
    with serving(cfg) as client:
        for url in ("/api/chats", "/api/stats", "/api/search?q=note", "/"):
            assert client.get(url).status == 200
    assert path.read_bytes() == before


def test_login(make_config, cfg):
    viewer = {"basic_auth_user": "me", "basic_auth_password": "пароль"}
    basic = lambda text: "Basic " + base64.b64encode(text.encode()).decode()  # noqa: E731
    with serving(make_config(viewer=viewer)) as client:
        assert client.get("/healthz").status == 200  # for the container health check
        for path in ("/", "/api/chats", f"/media/{sha(VIDEO)}", "/static/app.js"):
            reply = client.get(path)
            assert reply.status == 401 and reply.headers["WWW-Authenticate"].startswith("Basic")
            assert client.get(path, Authorization=basic("me:wrong")).status == 401
            assert client.get(path, Authorization="Basic %%%").status == 401
            assert client.get(path, Authorization=basic("me:пароль")).status == 200


def test_failed_logins_block_an_address_for_a_while(make_config, cfg):
    viewer = {"basic_auth_user": "me", "basic_auth_password": "right"}
    basic = lambda text: "Basic " + base64.b64encode(text.encode()).decode()  # noqa: E731
    with serving(make_config(viewer=viewer)) as client:
        for n in range(10):
            assert client.get("/", Authorization=basic(f"me:{n}")).status == 401
        reply = client.get("/", Authorization=basic("me:right"))
        assert reply.status == 429 and 0 < int(reply.headers["Retry-After"]) <= 60
        assert client.get("/healthz").status == 200


def test_login_guard():
    now = [0.0]
    guard = LoginGuard("me:right", limit=3, block_s=60, clients=2, clock=lambda: now[0])

    def attempt(client, password):
        text = base64.b64encode(f"me:{password}".encode()).decode()
        return guard.check(client, f"Basic {text}")

    for _ in range(9):  # neither of these is guessing
        assert guard.check("a", None) == "wrong"
        assert attempt("a", "old") == "wrong"
    attempt("a", "2")
    assert attempt("a", "right") == "ok"  # and does not reset the count
    attempt("a", "3")
    assert attempt("a", "right") == 60
    assert attempt("b", "right") == "ok"
    now[0] = 59.5
    assert attempt("a", "4") == 1
    now[0] = 60
    assert attempt("a", "right") == "ok"
    attempt("d", "1")
    now[0] = 100
    attempt("d", "2")
    now[0] = 130  # a minute after the first, but not after the last
    attempt("d", "3")
    assert attempt("d", "right") == 60
    now[0] = 200
    for password in "123":
        attempt("a", password)
    attempt("b", "1")
    attempt("c", "1")  # only two addresses are kept
    assert attempt("a", "right") == "ok"


def test_login_guard_repeats_and_order():
    now = [0.0]
    guard = LoginGuard("me:right", limit=3, block_s=60, clients=2, clock=lambda: now[0])

    def attempt(client, password, scheme="Basic"):
        text = base64.b64encode(f"me:{password}".encode()).decode()
        return guard.check(client, f"{scheme} {text}")

    assert attempt("a", "right", "Digest") == "wrong"
    attempt("a", "1")
    now[0] = 50
    attempt("a", "1")  # a repeat does not keep the older ones alive
    now[0] = 60
    attempt("a", "2")
    assert attempt("a", "right") == "ok"
    attempt("b", "1")
    attempt("a", "3")  # now b is the oldest
    attempt("c", "1")
    attempt("a", "4")
    assert attempt("a", "right") == 60


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("::ffff:10.0.0.1", "10.0.0.1", True),
        ("fd00:1:2:3::5", "fd00:1:2:3:aaaa::6", True),
        ("fe80::1%eth0", "fe80::2", True),
        ("fd00::1:2:3:4:5", "fd00:0:0:1::9", True),
        ("fd00::1:2:3:4:5", "fd00::2:2:3:4:5", False),
        ("fd00:1:2:3::5", "fd00:1:2:4::5", False),
        ("10.0.0.1", "10.0.0.2", False),
    ],
)
def test_one_client_can_have_many_ipv6_addresses(one, other, same):
    assert (client_key(one) == client_key(other)) == same


@pytest.mark.parametrize(
    ("host", "status"),
    [
        ("127.0.0.1:8080", 200),
        ("[::1]:8080", 200),
        ("localhost", 200),
        ("nas:8080", 200),
        ("VK.example.org.:443", 200),
        ("evil.example", 403),
        ("127.0.0.1.evil.example:8080", 403),
    ],
)
def test_foreign_host_names_are_refused(cfg, host, status):
    """Otherwise another website could read everything by DNS rebinding."""
    viewer = dataclasses.replace(cfg.viewer, allowed_hosts=("vk.example.org",))
    with serving(dataclasses.replace(cfg, viewer=viewer)) as client:
        assert client.get("/api/chats", Host=host).status == status
        assert client.get("/healthz", Host=host).status == 200


def test_a_body_is_not_the_next_request(client):
    hidden = b"GET /api/chats HTTP/1.1\r\nHost: x\r\n\r\n"
    head = f"GET /healthz HTTP/1.1\r\nHost: x\r\nContent-Length: {len(hidden)}\r\n\r\n"
    with socket.create_connection(("127.0.0.1", client.port), timeout=10) as raw:
        raw.sendall(head.encode() + hidden)
        with raw.makefile("rb") as reply:
            assert reply.read().count(b"HTTP/1.1 ") == 1


def test_odd_requests_are_no_server_errors(client):
    wanted = f"bytes={'9' * 5000}-"
    assert client.get(f"/media/{sha(VIDEO)}", Range=wanted).status == 200
    with socket.create_connection(("127.0.0.1", client.port), timeout=10) as raw:
        raw.sendall(b"GET http://[/ HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        with raw.makefile("rb") as reply:
            assert reply.readline().split()[1] == b"400"
    assert "results" in search(client, '"a\0b"')


def test_half_a_login_is_refused(make_config, cfg):
    with pytest.raises(ConfigError, match="set both the user"):
        ViewerServer(make_config(viewer={"basic_auth_user": "me"}))


# -- running it -------------------------------------------------------------------------


def test_catalog_updates_are_picked_up(cfg, client):
    assert len(client.json("/api/chats")["chats"]) == 3
    path = cfg.state.dir / "catalog.sqlite"
    copy = path.with_name("new.sqlite")
    source, target = sqlite3.connect(path), sqlite3.connect(copy)
    source.backup(target)
    target.execute("DELETE FROM message_text WHERE msg_id = '107'")
    target.commit()
    source.close()
    target.close()
    copy.replace(path)  # as the container does after a download
    assert len(search(client, "елк завтра")["results"]) == 1


def test_a_text_that_cannot_be_read_is_not_logged(cfg, caplog, capfd):
    db = sqlite3.connect(cfg.state.dir / "catalog.sqlite")
    db.execute("UPDATE conversations SET title = CAST(X'536563726574FF' AS TEXT)")
    db.commit()
    db.close()
    with serving(cfg) as client:
        reply = client.get("/api/chats")
    assert reply.status == 503 and b"Secret" not in reply.body
    assert "cannot read the catalog" in caplog.text
    assert "Secret" not in caplog.text + "".join(capfd.readouterr())


def test_needs_a_catalog(make_config):
    with pytest.raises(VkBackupError, match="vkbackup index"):
        ViewerServer(make_config())


def test_command_line(cfg, tmp_path):
    (tmp_path / "vkbackup.toml").write_text('[storage.options]\npath = "backup"\n')
    environment = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    process = subprocess.Popen(
        [sys.executable, "-m", "vkbackup", "-c", str(tmp_path / "vkbackup.toml"),
         "serve", "--port", "0"],
        stdout=subprocess.PIPE, text=True, env=environment,
    )  # fmt: skip
    try:
        match = re.search(r"http://127\.0\.0\.1:(\d+)/", process.stdout.readline())
        assert Client(int(match[1])).get("/healthz").status == 200
        process.send_signal(signal.SIGTERM)
        assert process.wait(10) == 0
    finally:
        process.kill()
        process.communicate()


@pytest.mark.parametrize(
    ("status", "category", "detail", "http_status", "text"),
    [
        (None, "photo", "", None, "Not downloaded yet"),
        ("not_found_or_denied", "doc", "document deleted", None, "Deleted from VK"),
        ("not_found_or_denied", "photo", "", 404, "Deleted from VK"),
        ("not_found_or_denied", "photo", "", 403, "Deleted or not accessible"),
        ("auth_required", "doc", "", None, "Needs a login; run `vkbackup fetch --session`"),
        ("excluded", "video", "over fetch.max_file_mb", 200, "Larger than the configured limit"),
        ("excluded", "video", "removed by the owner", None, "Removed from the backup"),
        ("placeholder", "photo", "", None, "The export has no link to it"),
        ("from_the_future", "photo", "", None, "from_the_future"),
    ],
)
def test_reasons(status, category, detail, http_status, text):
    assert reason(status, category, detail, http_status) == text


def test_every_status_has_a_reason():
    for status in Status:
        assert reason(status, "photo", "", None) != status
