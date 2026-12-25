"""Archives that come through the control socket instead of the import folder."""

from __future__ import annotations

import errno
import http.client
import io
import json
import os
import shutil
import socket
import time
from collections import namedtuple
from contextlib import closing

import pytest

from tests import test_control
from tests.test_control import Control
from vkbackup import control as control_module
from vkbackup import upload as upload_module
from vkbackup.errors import RefusedError
from vkbackup.upload import Body, CutOffError, Uploads

control = test_control.control  # the fixture
ZIP = {"Content-Type": "application/zip"}


def files(control: Control) -> list[str]:
    return sorted(path.name for path in control.box.inbox.iterdir())


def send(control: Control, body: bytes, **headers: str):
    return control.call("POST", "/upload", body, **{**ZIP, **headers})


def begin(control: Control, body: bytes, size: int | str) -> socket.socket:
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


def test_a_wrong_length_is_a_bad_request(control):
    with control:
        for length in ("-1", "abc", "1" * 16):
            reply = send(control, b"PK", **{"Content-Length": length})
            assert reply == (400, {"error": "bad_request"})


def test_the_answer_to_a_wrong_length_reaches_a_client_that_still_sends(control):
    with control, closing(begin(control, b"", "abc")) as client:
        reply = http.client.HTTPResponse(client)
        reply.begin()
        assert reply.status == 400
        time.sleep(0.3)
        client.sendall(b"PK")  # fails if the connection is already closed


def test_the_limit_itself_is_allowed(control, monkeypatch):
    data = control.box.archive.read_bytes()
    with control:
        monkeypatch.setattr(control.worker, "upload_limit", lambda: len(data) - 1)
        assert send(control, data)[0] == 413
        monkeypatch.setattr(control.worker, "upload_limit", lambda: len(data))
        assert send(control, data)[0] == 202


def test_silent_refused_clients_give_their_places_back_soon(control, monkeypatch):
    monkeypatch.setattr(control_module, "_DRAIN_IDLE_S", 0.3)
    with control, closing(begin(control, b"MZ not a zip", 1_000_000)) as client:
        client.recv(1000)
        begun = time.monotonic()
        while client.recv(1000):
            pass
        assert time.monotonic() - begun < 5


def test_refused_clients_that_go_on_sending_are_cut_off(control, monkeypatch):
    monkeypatch.setattr(control_module, "_DRAIN_S", 0.5)
    with control, closing(begin(control, b"MZ not a zip", 1_000_000)) as client:
        begun = time.monotonic()
        with pytest.raises(OSError):
            while time.monotonic() - begun < 8:
                client.sendall(b"x")
                time.sleep(0.05)
        assert time.monotonic() - begun < 5


def test_a_part_is_removed_when_the_worker_ends(control):
    data = control.box.archive.read_bytes()
    with control:
        client = begin(control, data[:10], len(data))
        control.until(lambda: files(control))
    with closing(client):
        assert files(control) == []


def test_the_log_has_no_folder_or_name(control, caplog):
    caplog.set_level("DEBUG")
    with control:
        assert send(control, control.box.archive.read_bytes())[0] == 202
        (name,) = files(control)
        control.box.inbox.chmod(0o500)
        try:
            if os.getuid():
                assert send(control, control.box.archive.read_bytes())[0] == 409
        finally:
            control.box.inbox.chmod(0o700)
    ours = [r.getMessage() for r in caplog.records if "upload" in r.getMessage()]
    assert ours and not any(name in m or str(control.box.inbox) in m for m in ours)


def test_a_body_that_ends_early_is_not_complete():
    body = Body(io.BufferedReader(io.BytesIO(b"PK")), 3)
    assert body.read() == b"PK"
    with pytest.raises(CutOffError):
        body.read()


def test_a_lost_connection_is_no_problem_of_the_disk(tmp_path):
    class Lost:
        def read1(self, _size):
            raise ConnectionResetError

    with pytest.raises(CutOffError):
        Uploads().receive(tmp_path, Body(Lost(), 10))
    assert list(tmp_path.iterdir()) == []


def test_cleaning_leaves_a_running_upload_alone(tmp_path):
    uploads = Uploads()
    part = tmp_path / ".upload-1.part"

    class Slow:
        def read1(self, _size):
            part.write_bytes(b"x")
            uploads.clean(tmp_path)
            assert part.exists()
            raise ConnectionResetError

    with pytest.raises(CutOffError):
        uploads.receive(tmp_path, Body(Slow(), 10))


@pytest.mark.parametrize(("spare", "fits"), [(-1, False), (0, True)])
def test_some_space_is_left_for_the_import(tmp_path, monkeypatch, spare, fits):
    usage = namedtuple("usage", "total used free")
    free = 100_000_000 + 4 + spare
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage(1, 1, free))
    with pytest.raises(RefusedError, match="not_zip" if fits else "no_space"):
        Uploads().receive(tmp_path, Body(io.BufferedReader(io.BytesIO(b"PK\3\4")), 4))


def test_a_quota_counts_as_a_full_disk(tmp_path, monkeypatch):
    def fail(*_args):
        raise OSError(errno.EDQUOT, "x")

    monkeypatch.setattr(upload_module.os, "open", fail)
    with pytest.raises(RefusedError, match="no_space"):
        Uploads().receive(tmp_path, Body(io.BufferedReader(io.BytesIO(b"PK\3\4")), 4))


def test_an_upload_that_begins_while_the_worker_ends_leaves_nothing(tmp_path):
    uploads = Uploads()
    uploads.close()  # there is no part yet that it could remove
    body = Body(io.BufferedReader(io.BytesIO(b"PK\3\4")), 4)
    with pytest.raises(CutOffError):
        uploads.receive(tmp_path, body)
    assert body.left == 4 and list(tmp_path.iterdir()) == []
