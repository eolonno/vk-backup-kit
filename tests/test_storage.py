from __future__ import annotations

import errno
import hashlib
import io
import json
import logging
import os
import shutil
import time
from pathlib import Path

import pytest

from vkbackup import cli, doctor
from vkbackup.catalog import Catalog
from vkbackup.errors import ConfigError, StorageError
from vkbackup.storage import (
    LocalBackend,
    RcloneBackend,
    StorageBackend,
    create_backend,
    public_name,
)
from vkbackup.storage import local as local_module
from vkbackup.storage import rclone as rclone_module
from vkbackup.util import files_below


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture(params=["local", "rclone-fake", "rclone-real"])
def backend(request: pytest.FixtureRequest, tmp_path: Path) -> StorageBackend:
    """The same contract for every backend. The real rclone runs only where installed."""
    if request.param == "local":
        return LocalBackend(tmp_path / "store")
    if request.param == "rclone-fake":
        return RcloneBackend("fake:store", binary=request.getfixturevalue("fake_rclone").binary)
    if shutil.which("rclone") is None:
        pytest.skip("rclone is not installed")
    config = tmp_path / "rclone.conf"
    config.touch()
    return RcloneBackend(str(tmp_path / "store"), config=config, extra_args=["--retries", "1"])


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "source.bin"
    path.write_bytes(b"hello")
    return path


def test_put_read_stat_list(backend, source, tmp_path):
    rel = "a b/Привет [1].bin"
    assert list(backend.list()) == [] and backend.stat(rel) is None
    assert backend.put(source, rel) == sha(b"hello")
    assert backend.exists(rel) and not backend.exists("a b")
    assert backend.stat(rel).size == 5
    assert [s.path for s in backend.list()] == [rel]
    assert [s.path for s in backend.list("a b")] == [rel]
    assert list(backend.list("nothing")) == []
    with backend.open_read(rel) as stream:
        assert stream.read() == b"hello"
    backend.download(rel, tmp_path / "back")
    assert (tmp_path / "back").read_bytes() == b"hello"


def test_put_replaces_content_of_the_same_size(backend, source):
    backend.put(source, "x")
    source.write_bytes(b"HELLO")
    backend.put(source, "x")
    assert backend.sha256("x") == sha(b"HELLO")


def test_put_rejects_a_wrong_hash(backend, source):
    with pytest.raises(StorageError, match="read-back mismatch"):
        backend.put(source, "x", "0" * 64)


def test_streams(backend):
    data = bytes(range(256)) * 5000
    backend.put_stream(io.BytesIO(data), "big/file", len(data))
    assert backend.sha256("big/file") == sha(data)
    with backend.open_read("big/file") as stream:  # stopping early must not raise or hang
        assert stream.read(3) == data[:3]


def test_stream_size_must_match(backend):
    with pytest.raises(StorageError):
        backend.put_stream(io.BytesIO(b"abc"), "x", 5)


def test_copy_and_move_never_overwrite(backend, source):
    backend.put(source, "a")
    backend.copy("a", "dir/b")
    backend.move("a", "dir/c", sha(b"hello"))
    assert sorted(s.path for s in backend.list()) == ["dir/b", "dir/c"]
    for action in (backend.copy, backend.move):
        with pytest.raises(StorageError, match="refusing to overwrite"):
            action("dir/b", "dir/c")
    assert backend.exists("dir/b")


def test_missing_files(backend):
    with pytest.raises(StorageError):
        backend.sha256("none")
    with pytest.raises(StorageError):
        backend.copy("none", "x")


@pytest.mark.parametrize("rel", ["../x", "/x", "a//b", "a/../b", "", "a\\b", "."])
def test_unsafe_paths_are_refused(backend, source, rel):
    with pytest.raises(StorageError, match="unsafe"):
        backend.put(source, rel)


def test_put_tree(backend, tmp_path):
    root = tmp_path / "tree"
    files = {f"d{i}/f {i}.txt": sha(str(i).encode()) for i in range(5)}
    for i, rel in enumerate(files):
        (root / rel).parent.mkdir(parents=True)
        (root / rel).write_text(str(i))
    files["d0/f 0.txt"] = "0" * 64
    assert list(backend.put_tree(root, files)) == ["d0/f 0.txt"]
    assert len(list(backend.list())) == 5


def test_check(backend):
    backend.check()
    assert list(backend.list()) == []


# -- local ------------------------------------------------------------------------------


def test_local_write_is_atomic(tmp_path):
    backend = LocalBackend(tmp_path)

    class Broken(io.BytesIO):
        def read(self, *_args):
            raise OSError(5, "I/O error")

    backend.put_stream(io.BytesIO(b"old"), "x", 3)
    with pytest.raises(StorageError):
        backend.put_stream(Broken(), "x", 3)
    assert (tmp_path / "x").read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["x"]


def test_local_check_reports_unusable_target(tmp_path):
    (tmp_path / "file").touch()
    with pytest.raises(StorageError, match="not a writable directory"):
        LocalBackend(tmp_path / "file" / "sub").check()


# -- rclone -----------------------------------------------------------------------------


def test_rclone_detects_corruption(fake_rclone, source, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_RCLONE_CORRUPT", "bad")
    backend = RcloneBackend("fake:", binary=fake_rclone.binary)
    with pytest.raises(StorageError, match="read-back mismatch"):
        backend.put(source, "bad.bin")
    (tmp_path / "t").mkdir()
    for name in ("bad.txt", "good.txt"):
        (tmp_path / "t" / name).write_bytes(b"hello")
    errors = backend.put_tree(tmp_path / "t", dict.fromkeys(["bad.txt", "good.txt"], sha(b"hello")))
    assert errors == {"bad.txt": "read-back mismatch"}


def test_rclone_command_lines(fake_rclone, source, tmp_path, monkeypatch):
    """Streams carry --size, big files go one by one, copies stay on the server."""
    monkeypatch.setattr(rclone_module, "_BATCH_LIMIT", 4)
    backend = RcloneBackend("fake:v", config=tmp_path / "c", binary=fake_rclone.binary)
    backend.put_stream(io.BytesIO(b"abc"), "s", 3)
    backend.put_tree(tmp_path, {"source.bin": sha(b"hello")})
    backend.copy("s", "t")
    calls = fake_rclone.calls()
    assert all(c[:2] == ["--config", str(tmp_path / "c")] for c in calls)
    commands = [c[2:] for c in calls]
    assert ["rcat", "--size", "3", "fake:v/s"] in commands
    assert ["copyto", "--ignore-times", str(source), "fake:v/source.bin"] in commands
    assert ["copyto", "fake:v/s", "fake:v/t"] in commands
    assert not any(c[0] == "copy" for c in commands)


def test_rclone_size_only_copy_reads_nothing_back(fake_rclone, source):
    backend = RcloneBackend("fake:", binary=fake_rclone.binary, verify_server_copy="size")
    backend.put(source, "a")
    before = len(fake_rclone.calls())
    backend.copy("a", "b")
    assert "cat" not in [c[0] for c in fake_rclone.calls()[before:]]


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("rclone:nc,pass=HUNTER2:vk/", "rclone:nc,[options hidden]"),
        ('rclone:nc,url="https://u:HUNTER2@x/",vendor=other:vk/', "rclone:nc,[options hidden]"),
        ('rclone:nc,pass="a:HUNTER2,b":', "rclone:nc,[options hidden]"),
        ("rclone:nc,user=o'x,pass='a:HUNTER2':vk/", "rclone:nc,[options hidden]"),
        ("rclone:nc,pass=a:HUNTER2:vk/", "rclone:nc,[options hidden]"),
        ("rclone:nc,pass='a:HUNTER2", "rclone:nc,[options hidden]"),
        ("rclone:secret:VK, old/", "rclone:secret:VK, old/"),
        ("local:/srv/a,b=c:d", "local:/srv/a,b=c:d"),
        ("mine", "mine"),
    ],
)
def test_names_are_shown_without_inline_options(name, shown):
    assert public_name(name) == shown


INLINE = "nc,pass='a:HUNTER2':vk"


def test_messages_hide_inline_options(make_config, tmp_path, caplog, monkeypatch):
    options = {"remote": INLINE}
    cfg = make_config(
        storage={"backend": "rclone", "options": options},
        enriched={"enabled": True, "backend": "rclone", "options": options},
    )
    backend = RcloneBackend(INLINE)
    catalog = Catalog(tmp_path / "names.sqlite")
    catalog.mark_stored("x", "other", "x")
    catalog.db.execute("INSERT INTO enriched(backend, path, sha256) VALUES('other', 'x', 'x')")
    with pytest.raises(ConfigError) as error:
        cli._require_known_storage(cfg, catalog, backend)
    monkeypatch.setattr(logging.getLogger("vkbackup"), "propagate", True)
    cli._warn_unknown_enriched(cfg, catalog, backend)
    catalog.close()
    shown = [
        str(error.value),
        caplog.text,
        doctor._describe(backend, ""),
        doctor._describe(backend, backend.identity),
    ]
    for text in shown:
        assert "rclone:nc,[options hidden]" in text and "HUNTER2" not in text


@pytest.mark.parametrize("remote", [INLINE, ":webdav,pass='a:HUNTER2':vk"])
def test_an_error_of_rclone_hides_inline_options(remote):
    stderr = f'CRITICAL: Failed to create file system for "{remote}/x": no such host'.encode()
    message = str(RcloneBackend(remote)._error("lsjson", 1, stderr))
    assert "HUNTER2" not in message and "no such host" in message


def test_rclone_identity_hides_inline_credentials():
    backend = RcloneBackend(":webdav,url='https://x',user=me,pass=SECRET:folder")
    assert backend.identity == "rclone:webdav:folder/"
    assert RcloneBackend("cloud:VK").identity == "rclone:cloud:VK/"


def test_rclone_missing_binary():
    with pytest.raises(StorageError, match="install rclone"):
        RcloneBackend("x:", binary="no-such-rclone").check()


def test_rclone_binary_with_arguments_is_not_shown():
    with pytest.raises(StorageError, match="extra_args") as error:
        RcloneBackend("x:", binary="rclone --webdav-pass hunter2").check()
    assert "hunter2" not in str(error.value)


@pytest.mark.parametrize(
    ("name", "options", "message"),
    [
        ("local", {}, "storage.options.path: required"),
        ("local", {"path": 1}, "storage.options.path: expected str"),
        ("local", {"path": "x", "pth": "y"}, "storage.options.pth: unknown option"),
        ("rclone", {"remote": "folder"}, "expected 'name:path'"),
        ("rclone", {"remote": "a:", "verify_server_copy": "no"}, "verify_server_copy"),
        ("ftp", {}, "unknown backend 'ftp'; available: local, rclone"),
    ],
)
def test_backend_options_are_validated(tmp_path, name, options, message):
    with pytest.raises(ConfigError, match=message.replace("(", r"\(")):
        create_backend(name, options, tmp_path, "storage")


@pytest.mark.parametrize(("start", "length"), [(0, 4), (3, 5), (1_279_990, 10), (0, 1_280_000)])
def test_ranges(backend, start, length):
    data = bytes(range(256)) * 5000
    backend.put_stream(io.BytesIO(data), "big/file", len(data))
    with backend.open_range("big/file", start, length) as stream:
        assert stream.read() == data[start : start + length]
    with backend.open_range("big/file", start, length) as stream:  # leaving early is fine
        assert stream.read(2) == data[start : start + 2]


def test_range_of_a_missing_file(backend):
    with pytest.raises(StorageError), backend.open_range("none", 0, 3) as stream:
        stream.read()


def test_a_remote_that_stops_sending_is_given_up(tmp_path, monkeypatch):
    binary = tmp_path / "rclone"
    binary.write_text("#!/bin/sh\nprintf 012\nexec sleep 60\n")
    binary.chmod(0o755)
    monkeypatch.setattr(RcloneBackend, "range_timeout_s", 0.4)
    backend = RcloneBackend("fake:store", binary=str(binary))
    started = time.monotonic()
    with (
        pytest.raises(StorageError, match="sent nothing"),
        backend.open_range("x", 0, 9) as stream,
    ):
        stream.read()
    assert time.monotonic() - started < 10


def test_a_remote_that_does_not_answer_is_given_up(tmp_path):
    binary = tmp_path / "rclone"
    binary.write_text("#!/bin/sh\nexec sleep 60\n")
    binary.chmod(0o755)
    backend = RcloneBackend("fake:store", binary=str(binary))
    backend.stat_timeout_s = 0.3
    with pytest.raises(StorageError, match="lsjson took more than"):
        backend.stat("x")


def test_a_slow_reader_does_not_count_as_a_stalled_remote(fake_rclone, source, monkeypatch):
    monkeypatch.setattr(RcloneBackend, "range_timeout_s", 1.0)
    backend = RcloneBackend("fake:store", binary=fake_rclone.binary)
    backend.put(source, "x")
    with backend.open_range("x", 0, 5) as stream:
        assert stream.read(1) == b"h"
        time.sleep(1.5)
        assert stream.read() == b"ello"


def test_rclone_asks_the_remote_for_the_range_only(fake_rclone, source):
    backend = RcloneBackend("fake:store", binary=fake_rclone.binary)
    backend.put(source, "x")
    with backend.open_range("x", 1, 3) as stream:
        assert stream.read() == b"ell"
    assert fake_rclone.calls()[-1] == ["cat", "--offset", "1", "--count", "3", "fake:store/x"]


@pytest.mark.parametrize("password", ['"HUNTER2"', "'a\\\\HUNTER2'", '"a""HUNTER2"'])
def test_an_error_of_rclone_hides_options_that_it_escapes(password):
    remote = f"nc,pass={password}:vk"
    for shown in (json.dumps(remote + "/x"), remote + "/x"):
        stderr = f"CRITICAL: Failed to create file system for {shown}: refused"
        message = str(RcloneBackend(remote)._error("lsjson", 1, stderr.encode()))
        assert "HUNTER2" not in message and "refused" in message


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root reads all")
def test_a_folder_without_permission_does_not_look_empty(tmp_path):
    backend = LocalBackend(tmp_path / "store")
    for name in ("open/a", "closed/b"):
        path = tmp_path / "store" / name
        path.parent.mkdir(parents=True)
        path.write_text("x")
    closed = tmp_path / "store/closed"
    closed.chmod(0)
    try:
        with pytest.raises(StorageError, match="cannot list"):
            list(backend.list())
        assert [s.path for s in backend.list("open")] == ["open/a"]
    finally:
        closed.chmod(0o700)
    assert [s.path for s in backend.list()] == ["closed/b", "open/a"]


def test_a_half_written_file_is_not_listed(tmp_path):
    (tmp_path / "a").write_text("x")
    (tmp_path / ".vkbackup-1.part").write_text("x")
    assert [s.path for s in LocalBackend(tmp_path).list()] == ["a"]


def test_a_file_that_disappears_while_listing_is_left_out(tmp_path, monkeypatch):
    backend = LocalBackend(tmp_path)
    for name in ("a", "b", "c"):
        (tmp_path / name).write_text("x")

    def files(root):
        found = list(files_below(root))
        (tmp_path / "b").unlink(missing_ok=True)
        return found

    monkeypatch.setattr(local_module, "files_below", files)
    assert [s.path for s in backend.list()] == ["a", "c"]


def test_files_below_a_folder(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "a/b").mkdir(parents=True)
    for name in ("one", "a/two", "a/b/three"):
        (root / name).write_text("x")
    (tmp_path / "other").mkdir()
    (tmp_path / "other/far").write_text("x")
    (root / "folder-link").symlink_to(tmp_path / "other")  # not followed
    (root / "file-link").symlink_to(tmp_path / "other/far")
    (root / "dead").symlink_to(tmp_path / "none")
    (root / "circle").symlink_to(root / "circle")
    names = sorted(p.relative_to(root).as_posix() for p in files_below(root))
    assert names == ["a/b/three", "a/two", "file-link", "one"]
    assert list(files_below(tmp_path / "none")) == []
    assert list(files_below(root / "one")) == []

    original = Path.stat

    def failing(self, **options):
        if self.name == "two":
            raise OSError(errno.EIO, "Input/output error")
        return original(self, **options)

    monkeypatch.setattr(Path, "stat", failing)
    with pytest.raises(OSError, match="Input/output"):
        list(files_below(root))
