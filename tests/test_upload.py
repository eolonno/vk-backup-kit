"""Archives that come through the control socket instead of the import folder."""

from __future__ import annotations

import errno
import http.client
import json
import shutil
import socket
import time
from collections import namedtuple
from contextlib import closing

import pytest

from tests import test_control
from tests.test_control import Control
from vkbackup import upload as upload_module

control = test_control.control  # the fixture
ZIP = {"Content-Type": "application/zip"}


def files(control: Control) -> list[str]:
    return sorted(path.name for path in control.box.inbox.iterdir())


def send(control: Control, body: bytes, **headers: str):
    return control.call("POST", "/upload", body, **{**ZIP, **headers})


def begin(control: Control, body: bytes, size: int) -> socket.socket:
    """An upload that stops after `body`."""
    client = socket.socket(socket.AF_UNIX)
    client.settimeout(10)
    client.connect(str(control.path))
    head = "POST /upload HTTP/1.1\r\nHost: worker\r\nContent-Type: application/zip\r\n"
    client.sendall(f"{head}Content-Length: {size}\r\n\r\n".encode() + body)
    return client


def test_an_uploaded_archive_is_imported(control):
    with control:
        assert send(control, control.box.archive.read_bytes()) == (202, {"ok": True})
        (name,) = files(control)
        assert name.startswith("upload-") and name.endswith(".zip")
        path = control.box.inbox / name
        assert path.read_bytes() == control.box.archive.read_bytes()
        assert path.stat().st_mode & 0o777 == 0o600
        control.until(lambda: control.status()["state"] == "idle")
        assert control.status()["counts"]["conversations"]


def test_two_uploads_do_not_replace_each_other(control):
    with control:
        for _ in range(2):
            assert send(control, control.box.archive.read_bytes())[0] == 202
        assert len(files(control)) == 2


@pytest.mark.parametrize("body", [b"MZ not a zip" * 99, b"PK\x03\x04 cut off" * 99, b"PK"])
def test_another_file_is_refused(control, body):
    with control:
        assert send(control, body) == (409, {"error": "not_zip"})
        assert files(control) == []


def test_another_file_is_refused_at_its_first_bytes(control):
    with control:
        with closing(begin(control, b"MZ not a zip", 1_000_000)) as client:
            reply = http.client.HTTPResponse(client)
            reply.begin()
            assert (reply.status, json.loads(reply.read())) == (409, {"error": "not_zip"})
        assert files(control) == []


def test_an_upload_needs_a_type_and_a_length(control):
    with control:
        assert send(control, b"PK", **{"Content-Type": "text/plain"})[0] == 415
        assert send(control, b"")[0] == 400
        assert files(control) == []


def test_an_upload_that_is_cut_off_leaves_nothing(control):
    data = control.box.archive.read_bytes()
    with control:
        with closing(begin(control, data[:-10], len(data))):
            control.until(lambda: files(control))
            (part,) = files(control)
            assert part.startswith(".upload-") and part.endswith(".part")
        control.until(lambda: not files(control))
        assert control.status()["state"] == "waiting"


def test_one_upload_at_a_time(control):
    data = control.box.archive.read_bytes()
    with control:
        with closing(begin(control, data[:10], len(data))):
            control.until(lambda: files(control))
            assert send(control, data) == (409, {"error": "busy"})
        control.until(lambda: not files(control))
        assert send(control, data)[0] == 202


def test_a_large_file_is_refused_before_it_is_sent(control):
    with control:
        size = control.worker.cfg.worker.max_upload_mb * 1_000_000 + 1
        with closing(begin(control, b"PK\x03\x04", size)) as client:
            assert b" 413 " in client.recv(1000)
        assert files(control) == []


def test_a_refusal_reaches_a_client_that_still_sends(control, monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage(1, 1, 0))
    with control:
        for _ in range(5):
            assert send(control, b"PK\x03\x04" * 1_000_000) == (409, {"error": "no_space"})
        assert files(control) == []


@pytest.mark.parametrize(
    ("code", "answer"), [(errno.ENOSPC, "no_space"), (errno.EIO, "not_writable")]
)
def test_a_problem_while_writing(control, monkeypatch, code, answer):
    def fail(_fd):
        raise OSError(code, "x")

    monkeypatch.setattr(upload_module.os, "fsync", fail)
    with control:
        assert send(control, control.box.archive.read_bytes()) == (409, {"error": answer})
        assert files(control) == []


def test_a_folder_that_is_not_there(control):
    control.box.inbox.rmdir()
    with control:
        assert send(control, control.box.archive.read_bytes()) == (409, {"error": "not_writable"})


def test_a_part_of_a_killed_worker_is_removed(control):
    ours = control.box.inbox / ".upload-1234.part"
    other = control.box.inbox / ".copy.part"
    for path in (ours, other):
        path.write_bytes(b"x")
    with control:
        control.until(lambda: not ours.exists())
        assert other.exists()


def test_an_upload_that_stands_still_ends(control, monkeypatch):
    monkeypatch.setattr(upload_module, "IDLE_S", 0.5)
    data = control.box.archive.read_bytes()
    with control, closing(begin(control, data[:10], len(data))):
        control.until(lambda: files(control))
        begun = time.monotonic()
        control.until(lambda: not files(control))
        assert time.monotonic() - begun < 5
