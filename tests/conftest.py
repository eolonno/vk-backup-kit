from __future__ import annotations

import io
import json
import sqlite3
import stat
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import requests
from PIL import Image

from tests import fake_export as fx
from tests.fake_export import Msg
from vkbackup import cli, logs
from vkbackup.catalog import Catalog
from vkbackup.config import Config, build_config

CDN = "https://sun9-1.userapi.com/impg"


def jpeg(color: str = "red", exif: Image.Exif | None = None) -> bytes:
    buffer = io.BytesIO()
    extra: dict[str, Any] = {"exif": exif} if exif else {}
    Image.new("RGB", (16, 12), color).save(buffer, "JPEG", **extra)
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def _clean_logging() -> Iterator[None]:
    yield
    logs.close_logging()
    logs._secrets.clear()


@dataclass
class FakeWeb:
    """Replaces the network. Each URL has a list of replies; the last one repeats."""

    routes: dict[str, list[Any]] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def add(self, url: str, body: bytes | str = b"", status: int = 200, **headers: str) -> None:
        data = body.encode() if isinstance(body, str) else body
        fields = {k.replace("_", "-"): v for k, v in headers.items()}
        self.routes.setdefault(url, []).append((status, data, fields))

    def fail(self, url: str) -> None:
        self.routes.setdefault(url, []).append(requests.ConnectionError("no route"))

    def send(self, request: requests.PreparedRequest, **_kwargs: Any) -> requests.Response:
        url = str(request.url)
        self.calls.append(url)
        replies = self.routes.get(url)
        if replies is None:
            raise AssertionError(f"unexpected request: {url}")
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(reply, Exception):
            raise reply
        response = requests.Response()
        response.status_code, body, headers = reply
        response.headers.update(headers)
        response.raw = io.BytesIO(body)
        response.url, response.request = url, request
        return response


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> FakeWeb:
    fake = FakeWeb()
    monkeypatch.setattr(
        requests.adapters.HTTPAdapter, "send", lambda _self, request, **kw: fake.send(request, **kw)
    )
    return fake


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    """A DM, Saved Messages, a group and a community with one of everything."""
    return fx.build(
        tmp_path / "Archive.zip",
        {
            fx.ALICE: (
                "Alice Example",
                [
                    Msg(1, "8:21:08 pm on 17 Aug 2018", attachments=[("Photo", f"{CDN}/a.jpg?size=1&sign=SIGNA")]),
                    Msg(2, "12:00:01 am on 1 Jan 2019", sender=None, attachments=[
                        ("Photo", f"{CDN}/b.jpg?size=1&sign=SIGNB"),
                        ("File", "https://psv4.userapi.com/c1/voice.ogg?extra=SIGNV"),
                    ]),
                    Msg(3, "9:30:00 am on 2 Mar 2019", attachments=[
                        ("Photo", "https://vk.com/photo2002_31"),
                        ("File", "https://vk.com/doc2002_32?hash=SIGNH"),
                        ("Video", "https://vk.com/video2002_33"),
                        ("Sticker", None),
                        ("2 attached messages", None),
                    ]),
                ],
            ),
            fx.OWNER: ("Saved Messages", [Msg(4, "1:02:03 pm on 5 May 2020", sender=None)]),
            fx.TEAM: (
                "Team: <b>A/B</b>",
                [Msg(5, "7:00:00 am on 4 Apr 2021", attachments=[
                    ("Photo", f"{CDN}/a-again.jpg?size=1&sign=SIGNC"),
                    ("Link", "https://example.org/page"),
                ])],
            ),
            -77: ("News", [Msg(6, "7:00:00 am on 6 Apr 2021", sender=-77, name="News")]),
        },
    )  # fmt: skip


@pytest.fixture
def make_config(tmp_path: Path, archive: Path) -> Callable[..., Config]:
    """Config for the synthetic export, without delays. Keyword arguments override tables."""

    def make(**tables: dict[str, Any]) -> Config:
        data: dict[str, Any] = {
            "export": {"path": str(archive)},
            "fetch": {
                "interval_s": 0, "jitter_s": 0, "per_host_interval_s": 0, "base_backoff_s": 0,
                "session": {"interval_s": 0, "jitter_s": 0},
            },
            "storage": {"options": {"path": "backup"}},
            "logging": {"console": "plain"},
        }  # fmt: skip
        for name, values in tables.items():
            data[name] = {**data.get(name, {}), **values}
        return build_config(data, tmp_path, env={})

    return make


@pytest.fixture
def catalog(tmp_path: Path) -> Iterator[Catalog]:
    cat = Catalog(tmp_path / "state" / "catalog.sqlite")
    yield cat
    cat.close()


@dataclass
class FakeRclone:
    binary: str
    root: Path
    log: Path

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in self.log.read_text().splitlines()]


@pytest.fixture
def fake_rclone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeRclone:
    script = Path(__file__).with_name("fake_rclone.py")
    binary = tmp_path / "bin" / "rclone"
    binary.parent.mkdir()
    binary.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S "{script}" "$@"\n')
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
    fake = FakeRclone(str(binary), tmp_path / "remote", tmp_path / "rclone.log")
    fake.root.mkdir()
    fake.log.touch()
    monkeypatch.setenv("FAKE_RCLONE_ROOT", str(fake.root))
    monkeypatch.setenv("FAKE_RCLONE_LOG", str(fake.log))
    return fake


# -- whole runs of the command line ------------------------------------------------------

A = f"{CDN}/a.jpg?size=1&sign=SIGNA"
B = f"{CDN}/b.jpg?size=1&sign=SIGNB"
C = f"{CDN}/a-again.jpg?size=1&sign=SIGNC"
VOICE = "https://psv4.userapi.com/c1/voice.ogg?extra=SIGNV"

CONFIG = """
[export]
path = "Archive.zip"
[scope]
{scope}
[fetch]
interval_s = 0
jitter_s = 0
per_host_interval_s = 0
base_backoff_s = 0
breaker_errors = 4
[fetch.session]
interval_s = 0
jitter_s = 0
cookies_file = "cookies.txt"
[storage]
backend = "{backend}"
[storage.options]
{options}
[enriched]
enabled = true
template = "{template}"
[logging]
console = "plain"
metrics_file = "metrics.json"
"""


class Project:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.store = root / "backup"
        self.configure()

    def configure(
        self,
        template="{chat_group}/{sha256}.{ext}",
        backend="local",
        options='path = "backup"',
        scope="",
    ) -> None:
        text = CONFIG
        for key, value in {
            "template": template, "backend": backend, "options": options, "scope": scope,
        }.items():  # fmt: skip
            text = text.replace(f"{{{key}}}", value, 1)
        (self.root / "vkbackup.toml").write_text(text)

    def run(self, *args: str) -> int:
        return cli.main(["-c", str(self.root / "vkbackup.toml"), *args])

    def files(self, folder: str = "") -> list[str]:
        base = self.store / folder
        return sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file())

    def sql(self, query: str) -> list[tuple]:
        db = sqlite3.connect(self.root / "state" / "catalog.sqlite")
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()

    def statuses(self) -> dict[str, int]:
        return dict(self.sql("SELECT status, COUNT(*) FROM results GROUP BY status"))

    @property
    def metrics(self) -> dict:
        return json.loads((self.root / "metrics.json").read_text())


@pytest.fixture
def project(archive, tmp_path) -> Project:
    return Project(tmp_path)


@pytest.fixture
def media(web):
    web.add(A, jpeg("red"))
    web.add(B, jpeg("blue"))
    web.add(C, jpeg("red"))  # the same picture under another link
    web.add(VOICE, b"OggS" + b"\0" * 60)
    return web


def damage(path: Path, table: str) -> None:
    """Overwrite the first page of a table, as a failing disk might."""
    db = sqlite3.connect(path)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    page = db.execute("SELECT rootpage FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
    size = db.execute("PRAGMA page_size").fetchone()[0]
    db.close()
    with path.open("r+b") as handle:
        handle.seek((page - 1) * size)
        handle.write(b"\xff" * size)
