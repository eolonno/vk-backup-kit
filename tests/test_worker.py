"""The worker: imports archives from a folder and tells the web app what is going on."""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

from tests import fake_export as fx
from tests.conftest import Project, damage
from tests.fake_export import Msg
from vkbackup.catalog import Catalog
from vkbackup.config import load_config
from vkbackup.errors import ConfigError, StorageError
from vkbackup.export import fingerprint
from vkbackup.fetcher import Fetcher
from vkbackup.locking import state_lock
from vkbackup.storage import LocalBackend, RcloneBackend
from vkbackup.util import write_json_atomic
from vkbackup.worker import Worker


class Box:
    """A project whose archive comes through the import folder."""

    def __init__(self, project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
        self.project, self.root = project, project.root
        self.inbox = self.root / "import"
        self.inbox.mkdir()
        self.archive = self.root / "Archive.zip"
        project.configure()
        path = self.root / "vkbackup.toml"
        path.write_text(
            path.read_text().replace('path = "Archive.zip"', "")
            + '\n[publish]\npath = "out/catalog.sqlite"\n'
            '[worker]\nimport_dir = "import"\nstatus_file = "out/status.json"\n'
            "settle_s = 30\npoll_s = 1\n"
        )
        self.now = 1000.0
        self.commands: list[list[str]] = []
        original = Worker._command

        def record(worker: Worker, *args: str) -> list[str]:
            self.commands.append(list(args))
            return original(worker, *args)

        monkeypatch.setattr(Worker, "_command", record)
        self.worker = self.new_worker()

    def new_worker(self) -> Worker:
        path = self.root / "vkbackup.toml"
        return Worker(load_config(path, env={}), path, clock=lambda: self.now)

    def drop(self, name: str = "Archive.zip", data: bytes | None = None) -> Path:
        target = self.inbox / name
        target.write_bytes(self.archive.read_bytes() if data is None else data)
        return target

    def tick(self, seconds: float = 0) -> None:
        self.now += seconds
        self.worker.tick()

    @property
    def status(self) -> dict:
        return json.loads((self.root / "out" / "status.json").read_text())


@pytest.fixture
def box(project, monkeypatch) -> Box:
    return Box(project, monkeypatch)


def test_waits_for_an_archive(box):
    box.tick()
    assert box.status["state"] == "waiting" and not box.commands


def test_imports_an_archive_once(box):
    box.drop()
    box.tick()
    assert box.status["state"] == "copying" and not box.commands
    box.tick(31)
    assert box.commands == [["index"]]
    assert box.status["state"] == "idle"
    assert box.status["counts"] == {"conversations": 4, "messages": 6, "attachments": 10}
    assert (box.root / "out" / "catalog.sqlite").exists()
    for _ in range(3):
        box.tick(31)
    box.worker = box.new_worker()  # also after a restart
    box.tick()
    box.tick(31)
    assert len(box.commands) == 1


def test_an_archive_that_still_grows_is_left_alone(box):
    data = box.archive.read_bytes()
    for part in (10, 200, 900):
        box.drop(data=data[:part])
        box.tick(31)
    assert not box.commands
    box.drop()
    box.tick(1)
    box.tick(31)
    assert box.commands == [["index"]] and box.status["state"] == "idle"


def test_a_new_archive_is_imported_too(box):
    box.drop()
    box.tick()
    box.tick(31)
    newer = fx.build(
        box.root / "newer.zip", {fx.ALICE: ("Alice", [Msg(9, "7:00:00 am on 4 Apr 2022")])}
    )
    target = box.drop("Archive2.zip", newer.read_bytes())
    os.utime(target, (time.time() + 60, time.time() + 60))
    box.tick()
    box.tick(31)
    assert len(box.commands) == 2 and box.status["counts"]["messages"] == 7


def test_a_broken_archive_is_reported_once(box):
    box.drop(data=b"PK this is not a zip")
    box.tick()
    box.tick(31)
    assert box.status["state"] == "failed" and box.status["error"] == "archive"
    for _ in range(3):
        box.tick(31)
    assert len(box.commands) == 1
    assert box.status["state"] == "failed"
    box.drop()
    box.tick()
    box.tick(31)
    assert len(box.commands) == 2 and box.status["state"] == "idle"


def test_waits_while_another_command_runs(box):
    box.drop()
    box.tick()
    with state_lock(box.root / "state"):
        box.tick(31)
        assert not box.commands and box.status["state"] == "busy"
    box.tick(1)
    assert box.commands == [["index"]]


def test_other_files_are_ignored(box):
    box.drop("notes.txt", b"x")
    box.drop(".Archive.zip.part", b"x")
    box.tick()
    box.tick(31)
    assert box.status["state"] == "waiting"


def test_the_status_has_nothing_private(box):
    box.drop("Olga Owner.zip")
    box.tick()
    box.tick(31)
    text = json.dumps(box.status)
    for private in ("Olga", "Alice", "Team", "zip", str(box.root), "http"):
        assert private not in text
    assert (box.root / "out" / "status.json").stat().st_mode & 0o777 == 0o600


def test_publishes_a_catalog_that_is_already_there(box):
    box.drop()
    box.tick()
    box.tick(31)
    (box.root / "out" / "catalog.sqlite").unlink()
    box.worker = box.new_worker()
    box.tick()
    assert box.commands[1:] == [["publish"]]
    assert (box.root / "out" / "catalog.sqlite").exists()


def test_upgrades_and_publishes_an_older_catalog(box):
    schema = (Path(__file__).parent / "schema_v1.sql").read_text()
    db = sqlite3.connect(box.root / "state" / "catalog.sqlite")
    db.executescript(schema)
    db.execute("INSERT INTO conversations VALUES(1, 'dm', 'Alice')")
    db.commit()
    db.close()
    box.tick()
    assert box.commands == [["publish"]] and box.status["state"] == "idle"
    assert box.status["counts"]["conversations"] == 1


def test_restores_the_catalog_from_the_storage(box):
    path = box.root / "vkbackup.toml"
    path.write_text(path.read_text().replace("[publish]", "[publish]\nupload = true"))
    box.worker = box.new_worker()
    box.drop()
    box.tick()
    box.tick(31)
    (box.root / "state").rename(box.root / "lost")
    (box.root / "out" / "catalog.sqlite").unlink()
    box.commands.clear()
    box.worker = box.new_worker()
    box.tick()
    assert box.commands == [["restore-catalog"], ["publish"]]
    assert box.status["counts"]["messages"] == 6


def use_upload(box):
    path = box.root / "vkbackup.toml"
    path.write_text(path.read_text().replace("[publish]", "[publish]\nupload = true"))
    box.worker = box.new_worker()


def replace_command(monkeypatch, name, code):
    """Let one command do something else."""
    original = Worker._command

    def command(worker, *args):
        real = original(worker, *args)
        return [sys.executable, "-c", code] if args[0] == name else real

    monkeypatch.setattr(Worker, "_command", command)


@pytest.mark.parametrize("code", [1, 3, -9])
def test_a_temporary_problem_is_tried_again(box, monkeypatch, code):
    end = "os.kill(os.getpid(), 9)" if code == -9 else f"sys.exit({code})"
    with monkeypatch.context() as patch:
        replace_command(patch, "index", f"import os, sys; {end}")
        box.drop()
        box.tick()
        box.tick(31)
        assert (box.status["state"], box.status["error"]) == ("failed", "import")
        box.tick(5)
        assert len(box.commands) == 1  # not at once
        box.tick(31)
        box.tick(31)
        assert len(box.commands) == 2  # and with growing pauses
    box.tick(31)
    assert len(box.commands) == 3
    assert box.status["state"] == "idle" and box.status["error"] is None


def test_an_import_is_kept_if_only_the_upload_failed(box):
    use_upload(box)
    blocked = box.project.store
    blocked.write_bytes(b"not a folder")
    box.drop()
    box.worker._checked = True
    box.tick()
    box.tick(31)
    assert (box.status["state"], box.status["error"]) == ("failed", "publish")
    assert box.status["counts"]["messages"] == 6
    blocked.unlink()
    box.worker = box.new_worker()  # also after a restart
    box.tick(31)
    assert [c[0] for c in box.commands].count("index") == 1
    assert box.status["state"] == "idle"
    assert (blocked / "catalog" / "catalog.sqlite").exists()


def test_nothing_is_imported_while_the_storage_is_offline(box, monkeypatch):
    use_upload(box)

    def offline(self, rel):
        raise StorageError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(LocalBackend, "stat", offline)
        box.drop()
        box.tick()
        box.tick(31)
        assert (box.status["state"], box.status["error"]) == ("failed", "restore")
        assert not box.commands
    box.tick(3600)
    box.tick(31)
    assert box.status["state"] == "idle"


def test_a_damaged_catalog_in_the_storage_is_not_fetched_again_and_again(box):
    use_upload(box)
    target = box.project.store / "catalog" / "catalog.sqlite"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"damaged" * 100)
    box.drop()
    for _ in range(20):
        box.tick(31)
    assert 2 <= len(box.commands) <= 6
    assert {c[0] for c in box.commands} == {"restore-catalog"}


def test_stop_during_a_restore_starts_nothing_else(box, monkeypatch):
    use_upload(box)
    target = box.project.store / "catalog" / "catalog.sqlite"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"x")
    box.drop()
    original = Worker._run

    def stopped(worker, *args, **more):
        if args[0] == "restore-catalog":
            worker.stop.set()
            return 2
        return original(worker, *args, **more)

    monkeypatch.setattr(Worker, "_run", stopped)
    box.tick()
    box.tick(31)
    assert not box.commands and not box.worker.catalog.exists()


def test_no_command_starts_after_the_stop(box):
    box.worker.stop.set()
    assert box.worker._run("index", state="importing") == 2
    assert not box.commands


def test_a_failed_publish_is_visible_and_repeated(box, monkeypatch):
    box.drop()
    box.tick()
    box.tick(31)
    published = box.root / "out" / "catalog.sqlite"
    published.write_bytes(b"damaged" * 100)
    box.worker = box.new_worker()
    with monkeypatch.context() as patch:
        replace_command(patch, "publish", "import sys; sys.exit(1)")
        box.tick()
        assert (box.status["state"], box.status["error"]) == ("failed", "publish")
    box.tick(31)
    assert box.status["state"] == "idle"
    assert Catalog.open_readonly(published).totals()["messages"] == 6


def test_an_older_archive_never_replaces_a_newer_one(box):
    now = time.time()
    old, new = box.drop("old.zip"), box.drop("new.zip")
    os.utime(old, (now - 100, now - 100))
    os.utime(new, (now, now))
    box.tick()
    box.tick(31)
    new.unlink()
    for _ in range(3):
        box.tick(31)
    box.worker = box.new_worker()
    box.tick()
    box.tick(31)
    assert box.commands == [["index"]] and box.status["state"] == "idle"


@pytest.mark.skipif(sys.platform != "linux", reason="other systems refuse such names")
def test_a_name_that_is_not_text(box):
    box.drop().rename(box.inbox / os.fsdecode(b"\xff.zip"))
    box.tick()
    box.tick(31)
    box.worker = box.new_worker()
    box.tick()
    box.tick(31)
    assert box.commands == [["index"]] and box.status["state"] == "idle"


def test_a_status_that_cannot_be_written_stops_nothing(box):
    (box.root / "out").mkdir()
    (box.root / "out" / "status.json").mkdir()
    box.drop()
    box.tick()
    box.tick(31)
    assert (box.root / "out" / "catalog.sqlite").exists()


def test_the_loop_survives_a_bug(box, monkeypatch):
    calls = []

    def tick(self):
        calls.append(1)
        if len(calls) == 2:
            self.stop.set()
        raise RuntimeError("bug")

    monkeypatch.setattr(Worker, "tick", tick)
    monkeypatch.setattr("vkbackup.worker._RETRY_S", 0)
    box.worker.run()
    assert len(calls) == 2 and box.status["error"] == "worker"


def test_a_command_that_ignores_the_stop_is_killed(box, monkeypatch):
    code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
    replace_command(monkeypatch, "index", code)
    monkeypatch.setattr("vkbackup.worker._KILL_AFTER_S", 0.5)
    monkeypatch.setattr("vkbackup.worker._STATUS_INTERVAL_S", 0.2)
    threading.Timer(1.5, box.worker.stop.set).start()
    started = time.monotonic()
    assert box.worker._run("index", state="importing") == -signal.SIGKILL
    assert time.monotonic() - started < 10


def test_no_command_outlives_a_crash_of_the_worker(box, monkeypatch):
    pid = box.root / "pid"
    code = f"import os, time; open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    replace_command(monkeypatch, "index", code)

    def crash(*args, **more):
        if pid.exists() and pid.read_text():
            raise RuntimeError("bug")

    monkeypatch.setattr(Worker, "_write_status", crash)
    with pytest.raises(RuntimeError):
        box.worker._run("index", state="importing")
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


def test_progress_ends_with_the_command(project, monkeypatch):
    seen = []
    original = Catalog.add_messages

    def look(self, *args, **more):
        seen.append(json.loads((project.root / "state" / "progress.json").read_text())["command"])
        return original(self, *args, **more)

    monkeypatch.setattr(Catalog, "add_messages", look)
    project.run("index")
    assert set(seen) == {"index"}
    assert not (project.root / "state" / "progress.json").exists()


def test_publish_ends_cleanly_on_sigterm(box, monkeypatch):
    box.drop()
    box.tick()
    box.tick(31)
    before = signal.getsignal(signal.SIGTERM)

    def interrupted(cfg, catalog):
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(5)

    monkeypatch.setattr("vkbackup.cli.publish", interrupted)
    assert box.project.run("publish") == 2
    assert signal.getsignal(signal.SIGTERM) == before


@pytest.mark.parametrize("table", ["runs", "conversations"])
def test_a_damaged_catalog_is_visible_and_replaces_nothing(box, table):
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    copies = [box.root / "out" / "catalog.sqlite", box.project.store / "catalog" / "catalog.sqlite"]
    before = [path.read_bytes() for path in copies]
    damage(box.root / "state" / "catalog.sqlite", table)
    box.commands.clear()
    box.worker = box.new_worker()
    for _ in range(3):
        box.tick(31)
        assert (box.status["state"], box.status["error"]) == ("failed", "publish")
    assert [path.read_bytes() for path in copies] == before
    assert {c[0] for c in box.commands} == {"publish"}


def test_an_empty_catalog_does_not_block_the_import(box):
    """The upload failed, then the catalog was lost, and the next import was stopped early."""
    box.worker._remember(publish=True)
    Catalog(box.root / "state" / "catalog.sqlite").close()
    box.drop()
    for _ in range(3):
        box.tick(31)
    assert box.status["state"] == "idle" and box.status["counts"]["messages"] == 6


INTERRUPTED_UPLOAD = """
import os, sys, time
from vkbackup import cli
from vkbackup.storage import LocalBackend

def put(self, local, rel, sha256=None):
    target = self._path(rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(local.read_bytes()[:5000])  # a storage that writes in place
    os.kill(os.getpid(), int(sys.argv[1]))
    time.sleep(10)

LocalBackend.put = put
sys.exit(cli.main(sys.argv[2:]))
"""


@pytest.mark.parametrize("command", ["index", "verify", "publish"])
@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGKILL])
def test_an_upload_cut_off_by_a_stop_is_repeated(box, command, signum):
    """The worker is gone too, so only the catalog can tell."""
    use_upload(box)
    archive = box.drop()
    if command != "index":
        box.tick()
        box.tick(31)
    config = str(box.root / "vkbackup.toml")
    subprocess.run(
        [sys.executable, "-c", INTERRUPTED_UPLOAD, str(int(signum)), "-c", config, command],
        env={**os.environ, "VKBACKUP_EXPORT": str(archive)},
        check=False,
    )
    stored = box.project.store / "catalog" / "catalog.sqlite"
    assert stored.stat().st_size == 5000
    box.commands.clear()
    box.worker = box.new_worker()
    box.tick()
    box.tick(31)
    assert box.commands == [["publish"]] and box.status["state"] == "idle"
    with closing(sqlite3.connect(stored)) as db:
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert db.execute("SELECT COUNT(*) FROM messages").fetchone() == (6,)
    box.worker = box.new_worker()
    box.tick()
    assert len(box.commands) == 1  # and only once


def test_another_storage_gets_its_copy_after_a_restart(box):
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    path = box.root / "vkbackup.toml"
    other = 'upload = true\nremote_path = "b.sqlite"'
    path.write_text(path.read_text().replace("upload = true", other))
    box.worker = box.new_worker()
    box.tick()
    assert (box.project.store / "b.sqlite").exists()


def test_a_damaged_catalog_that_is_moved_away_is_restored(box):
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    damage(box.root / "state" / "catalog.sqlite", "conversations")
    box.worker = box.new_worker()
    box.tick()
    assert box.status["error"] == "publish"
    for path in (box.root / "state").glob("catalog.sqlite*"):
        path.unlink()
    box.commands.clear()
    box.tick(1)
    assert box.commands[0] == ["restore-catalog"]
    box.tick(3600)
    assert box.status["state"] == "idle" and box.status["counts"]["messages"] == 6


def test_a_catalog_that_was_locked_for_a_moment_is_looked_at_again(box, monkeypatch):
    box.drop()
    box.tick()

    def locked(_path):
        raise sqlite3.OperationalError("database is locked")

    original = Worker._run

    def run(worker, *args, **more):
        code = original(worker, *args, **more)
        monkeypatch.setattr(Catalog, "open_readonly", locked)
        return code

    with monkeypatch.context() as patch:
        patch.setattr(Worker, "_run", run)
        readable = Catalog.open_readonly
        box.tick(31)
    monkeypatch.setattr(Catalog, "open_readonly", readable)
    assert box.status["counts"] is None
    box.tick(1)
    assert box.status["state"] == "idle" and box.status["counts"]["messages"] == 6
    assert box.commands == [["index"]]


def test_a_stored_copy_that_was_missed_is_made_while_running(box):
    """A command by hand can begin and die between two looks."""
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    with closing(sqlite3.connect(box.root / "state" / "catalog.sqlite")) as db:
        db.execute("DELETE FROM meta WHERE key = 'uploaded'")
        db.commit()
    box.commands.clear()
    box.tick(1)
    assert not box.commands  # not at every look
    box.tick(301)
    assert box.commands == [["publish"]] and box.status["state"] == "idle"
    box.tick(301)
    assert len(box.commands) == 1


def test_what_a_bad_archive_added_is_stored_later(box):
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    bad = box.inbox / "bad.zip"
    other = [Msg(n, "7:00:00 am on 4 Apr 2022") for n in range(300, 340)]
    many = [Msg(n, "7:00:00 am on 4 Apr 2022") for n in range(500, 700)]
    data = fx.build(
        bad, {2_000_000_001: ("Good", other), 2_000_000_002: ("Bad", many)}
    ).read_bytes()
    middle = data.rindex(b"7:00:00")
    bad.write_bytes(data[:middle] + b"9" + data[middle + 1 :])
    os.utime(bad, (time.time() + 1, time.time() + 1))
    box.project.store.rename(box.root / "offline")
    box.project.store.write_bytes(b"not a folder")
    box.tick()
    box.tick(31)
    assert box.status["error"] == "archive"
    bad.unlink()
    box.project.store.unlink()
    (box.root / "offline").rename(box.project.store)
    box.tick(31)
    box.tick(31)
    assert box.status["state"] == "idle" and box.status["counts"]["messages"] == 46
    with closing(sqlite3.connect(box.project.store / "catalog" / "catalog.sqlite")) as db:
        assert db.execute("SELECT COUNT(*) FROM messages").fetchone() == (46,)


@pytest.mark.parametrize("hours", [1, 14, 23.99])
@pytest.mark.parametrize("removed", [True, False])
def test_an_archive_dated_some_hours_ahead_hides_nothing(box, hours, removed):
    """For example because of a wrong time zone."""
    ahead = box.drop("ahead.zip")
    os.utime(ahead, (time.time() + hours * 3600,) * 2)
    box.tick()
    box.tick(31)
    if removed:
        ahead.unlink()
    fx.build(box.inbox / "b.zip", {fx.ALICE: ("Alice", [Msg(9, "7:00:00 am on 4 Apr 2022")])})
    for _ in range(4):
        box.tick(31)
    assert box.commands == [["index"], ["index"]] and box.status["counts"]["messages"] == 7


def test_a_bad_archive_is_not_tried_again_after_a_restart(box):
    box.drop()
    box.tick()
    box.tick(31)
    bad = box.drop("bad.zip", b"PK this is not a zip")
    os.utime(bad, (time.time() + 1, time.time() + 1))
    box.tick()
    box.tick(31)
    box.worker = box.new_worker()
    box.tick()
    box.tick(301)
    assert box.commands == [["index"], ["index"]] and box.status["error"] == "archive"


@pytest.mark.parametrize(
    ("old", "new", "times"),
    [
        ("upload = true", 'upload = true\nremote_path = "b.sqlite"', 1),
        ("upload = true", "upload = false", 0),
        ('path = "out/catalog.sqlite"', 'path = "out/other.sqlite"', 1),
    ],
)
def test_changed_settings_are_used_without_a_restart(box, old, new, times):
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    path = box.root / "vkbackup.toml"
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))
    box.commands.clear()
    for _ in range(20):
        box.tick(301)
    assert box.commands == [["publish"]] * times and box.status["state"] == "idle"
    assert (box.project.store / "b.sqlite").exists() == ("b.sqlite" in new)
    assert (box.root / "out" / "other.sqlite").exists() == ("other" in new)
    path.write_text(text)
    for _ in range(20):
        box.tick(301)
    assert len(box.commands) <= times + 1 and box.status["state"] == "idle"
    with closing(sqlite3.connect(box.root / "state" / "catalog.sqlite")) as db:
        db.execute("DELETE FROM meta WHERE key = 'uploaded'")
        db.commit()
    box.commands.clear()
    box.tick(301)
    box.tick(301)
    assert box.commands == [["publish"]]


@pytest.mark.parametrize("text", ["not toml", '[state]\ndir = "elsewhere"\n'])
def test_settings_that_cannot_be_used_change_nothing(box, text):
    box.drop()
    box.tick()
    box.tick(31)
    path = box.root / "vkbackup.toml"
    good = path.read_text()
    path.write_text(good + text if "state" in text else text)
    box.commands.clear()
    with pytest.raises(ConfigError):
        box.tick(301)
    assert not box.commands
    path.write_text(good)
    box.tick(301)
    assert box.status["state"] == "idle"


def test_corrected_settings_are_tried_at_once(box):
    """Not after the pause that the wrong ones have caused."""
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    path = box.root / "vkbackup.toml"
    good = path.read_text()
    (box.root / "file").write_bytes(b"not a folder")
    path.write_text(good.replace("out/catalog.sqlite", "file/catalog.sqlite"))
    for _ in range(8):
        box.tick(301)
    assert box.status["error"] == "publish"
    path.write_text(good.replace("out/catalog.sqlite", "out/other.sqlite"))
    box.commands.clear()
    box.tick(1)
    assert box.commands == [["publish"]] and box.status["state"] == "idle"


def test_a_copy_that_is_wrong_after_publishing_is_made_again(box, monkeypatch):
    """For example because a command by hand began and died right after it."""
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    box.worker._remember(publish=True)
    box.commands.clear()
    original = Worker._run

    def run(worker, *args, **more):
        code = original(worker, *args, **more)
        if len(box.commands) < 3:
            with closing(sqlite3.connect(box.root / "state" / "catalog.sqlite")) as db:
                db.execute("DELETE FROM meta WHERE key = 'uploaded'")
                db.commit()
        return code

    monkeypatch.setattr(Worker, "_run", run)
    box.tick(1)
    assert box.commands == [["publish"]] and box.status["error"] == "publish"
    box.tick(1)
    assert len(box.commands) == 1  # with growing pauses
    for _ in range(10):
        box.tick(61)
    assert len(box.commands) == 3 and box.status["state"] == "idle"


@pytest.mark.parametrize("changed", [0, -5])
def test_an_archive_without_a_date_is_imported(box, changed):
    """Some programs set the date to 1970."""
    os.utime(box.drop(), (changed, changed))
    box.tick()
    box.tick(31)
    assert box.commands == [["index"]] and box.status["state"] == "idle"


@pytest.mark.parametrize("ahead", [True, False])
def test_bad_archives_do_not_block_a_good_one(box, ahead):
    """Each bad one is tried once, also after a restart."""
    base = time.time() + (3600 if ahead else -3600)
    names = ("bad1.zip", "good.zip", "bad2.zip")
    for number, name in enumerate(names):
        data = None if name == "good.zip" else b"PK not a zip" + b" " * number
        os.utime(box.drop(name, data), (base + number * 60,) * 2)
    for _ in range(8):
        box.tick(31)
    tried = len(box.commands)
    assert box.status["counts"]["messages"] == 6 and tried <= 3
    box.worker = box.new_worker()
    for _ in range(4):
        box.tick(301)
    assert len(box.commands) == tried


def test_archives_dated_ahead_are_imported_oldest_first(box):
    for hours in (2, 1):
        os.utime(
            box.drop(f"{hours}.zip", box.archive.read_bytes() + b" " * hours),
            (time.time() + hours * 3600,) * 2,
        )
    for _ in range(6):
        box.tick(31)
    with closing(sqlite3.connect(box.root / "state" / "catalog.sqlite")) as db:
        used = json.loads(db.execute("SELECT value FROM meta WHERE key = 'exports'").fetchone()[0])
    assert [item[0] for item in used] == [
        fingerprint(box.inbox / name)[0] for name in ("1.zip", "2.zip")
    ]


def test_a_failing_publish_is_not_tried_at_every_look(box):
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    box.project.store.rename(box.root / "offline")
    box.project.store.write_bytes(b"not a folder")
    box.worker._remember(publish=True)
    box.commands.clear()
    for _ in range(20):
        box.tick(1)
    assert box.commands == [["publish"]]


@pytest.mark.parametrize("hours", [14, 24 * 300])
def test_each_archive_is_imported_once_whatever_its_date(box, hours, monkeypatch):
    """A new one that is dated ahead must not wait behind an old one, or take turns with it."""
    box.drop("a.zip")
    box.tick()
    box.tick(31)
    ahead = box.inbox / "ahead.zip"
    fx.build(ahead, {fx.ALICE: ("Alice", [Msg(9, "7:00:00 am on 4 Apr 2022")])})
    os.utime(ahead, (time.time() + hours * 3600,) * 2)
    for _ in range(6):
        box.tick(31)
    assert box.commands == [["index"]] * 2 and box.status["counts"]["messages"] == 7
    box.worker = box.new_worker()
    now = time.time_ns()
    for passed in (0, hours - 1, hours + 1):  # the date passes from "ahead" to "past"
        monkeypatch.setattr(time, "time_ns", lambda passed=passed: now + passed * 3600 * 10**9)
        for _ in range(4):
            box.tick(31)
    assert len(box.commands) == 2 and box.status["state"] == "idle"


def test_an_unused_old_archive_does_not_hide_one_dated_ahead(box):
    box.drop("a.zip")
    box.tick()
    box.tick(31)
    old = box.drop("old.zip", box.archive.read_bytes() + b" ")
    os.utime(old, (1, 1))
    ahead = box.inbox / "ahead.zip"
    fx.build(ahead, {fx.ALICE: ("Alice", [Msg(9, "7:00:00 am on 4 Apr 2022")])})
    os.utime(ahead, (time.time() + 14 * 3600,) * 2)
    for _ in range(6):
        box.tick(31)
    assert len(box.commands) == 2 and box.status["counts"]["messages"] == 7


def test_an_archive_that_is_too_old_is_reported_once(box, caplog):
    box.drop("a.zip")
    box.tick()
    box.tick(31)
    os.utime(box.drop("old.zip", box.archive.read_bytes() + b" "), (1, 1))
    for _ in range(5):
        box.tick(31)
    assert caplog.text.count("older than the one already imported") == 1
    assert len(box.commands) == 1 and box.status["state"] == "idle"


def test_a_catalog_that_knows_only_its_last_archive(box):
    """From before all of them were remembered."""
    box.drop()
    box.tick()
    box.tick(31)
    with closing(sqlite3.connect(box.root / "state" / "catalog.sqlite")) as db:
        db.execute("DELETE FROM meta WHERE key = 'exports'")
        db.commit()
    box.worker = box.new_worker()
    for _ in range(3):
        box.tick(31)
    assert len(box.commands) == 1 and box.status["state"] == "idle"


def mark_unfinished(box):
    with closing(sqlite3.connect(box.root / "state" / "catalog.sqlite")) as db:
        db.execute("INSERT INTO meta VALUES('import_running', '1')")
        db.commit()


def test_an_unfinished_import_is_repeated_or_shown(box):
    archive = box.drop()
    box.tick()
    box.tick(31)
    mark_unfinished(box)
    box.worker = box.new_worker()
    box.tick()
    box.tick(31)
    assert box.commands == [["index"], ["index"]] and box.status["state"] == "idle"
    mark_unfinished(box)
    archive.unlink()
    box.worker = box.new_worker()
    box.tick()
    assert (box.status["state"], box.status["error"]) == ("failed", "import")


def test_an_archive_from_the_future_does_not_hide_others(box):
    fx.build(box.inbox / "b.zip", {fx.ALICE: ("Alice", [Msg(9, "7:00:00 am on 4 Apr 2022")])})
    future = box.drop("future.zip")
    os.utime(future, (time.time() + 10**7, time.time() + 10**7))
    for _ in range(4):
        box.tick(31)
    # First the one with a normal date, then the other, and each only once.
    assert box.commands == [["index"]] * 2 and box.status["counts"]["messages"] == 7
    with closing(sqlite3.connect(box.root / "state" / "catalog.sqlite")) as db:
        used = json.loads(db.execute("SELECT value FROM meta WHERE key = 'exports'").fetchone()[0])
    assert [item[0] for item in used] == [
        fingerprint(box.inbox / name)[0] for name in ("b.zip", "future.zip")
    ]


def broken_after(path: Path, chats: dict, moment: str) -> None:
    """An archive whose last page is damaged, so that the chats before it can be read."""
    data = fx.build(path, chats).read_bytes()
    middle = data.rindex(moment.encode())
    path.write_bytes(data[:middle] + b"9" + data[middle + 1 :])


def titles(box) -> dict[int, str]:
    with closing(sqlite3.connect(box.root / "state" / "catalog.sqlite")) as db:
        return dict(db.execute("SELECT peer_id, title FROM conversations"))


@pytest.mark.parametrize("late", [True, False])
@pytest.mark.parametrize("bad", [1, 3])
def test_an_older_archive_does_not_replace_what_a_newer_bad_one_brought(box, late, bad):
    """Also with several bad ones: the newest has the last word, without many repetitions."""
    moment = "7:00:00 am on 4 Apr 2022"
    first, last = 2_000_000_001, 2_000_000_002
    many = [Msg(n, moment) for n in range(500, 700)]
    base = time.time() - 3600
    good = box.inbox / "good.zip"

    def add_good() -> None:
        fx.build(good, {first: ("Old", [Msg(1, moment)]), last: ("Only here", [Msg(2, moment)])})
        os.utime(good, (base, base))

    if not late:
        add_good()
    for number in range(1, bad + 1):
        path = box.inbox / f"bad{number}.zip"
        broken_after(
            path, {first: (f"New {number}", [Msg(1, moment)]), last: ("Bad", many)}, moment
        )
        os.utime(path, (base + number, base + number))
    for _ in range(20):
        box.tick(31)
    if late:
        add_good()
        for _ in range(20):
            box.tick(31)
    assert titles(box) == {first: f"New {bad}", last: "Only here"}
    imports = box.commands.count(["index"])
    assert imports <= (bad + 1) ** 2
    box.worker = box.new_worker()
    for _ in range(10):
        box.tick(301)
    assert box.commands.count(["index"]) == imports and box.status["error"] == "archive"


@pytest.mark.parametrize("hours", [-1, 24])
def test_a_newer_archive_replaces_what_a_bad_one_brought(box, hours):
    """Also if the bad one had a date in the future, which says nothing about its age."""
    moment = "7:00:00 am on 4 Apr 2022"
    first, last = 2_000_000_001, 2_000_000_002
    many = [Msg(n, moment) for n in range(500, 700)]
    bad = box.inbox / "bad.zip"
    broken_after(bad, {first: ("From bad", [Msg(1, moment)]), last: ("Bad", many)}, moment)
    os.utime(bad, (time.time() + hours * 3600,) * 2)
    for _ in range(3):
        box.tick(31)
    assert titles(box) == {first: "From bad"}
    fx.build(box.inbox / "new.zip", {first: ("Newest", [Msg(1, moment)])})
    for _ in range(4):
        box.tick(31)
    assert titles(box) == {first: "Newest"}


def test_a_good_archive_dated_ahead_comes_before_a_bad_one(box):
    os.utime(box.drop("bad.zip", b"PK not a zip"), (time.time() - 60,) * 2)
    box.tick()
    box.tick(31)
    os.utime(box.drop("ahead.zip"), (time.time() + 7200,) * 2)
    for _ in range(4):
        box.tick(31)
    assert box.status["counts"]["messages"] == 6


@pytest.mark.parametrize("bad", [7, "x", [3], {"a": 1}])
def test_a_strange_note_about_bad_archives_is_ignored(box, bad):
    box.drop()
    box.tick()
    box.tick(31)
    box.worker._remember(bad=bad)
    fx.build(box.inbox / "b.zip", {fx.ALICE: ("Alice", [Msg(9, "7:00:00 am on 4 Apr 2022")])})
    box.tick()
    box.tick(31)
    assert box.status["state"] == "idle" and box.status["counts"]["messages"] == 7


def test_a_new_catalog_gets_an_archive_that_was_refused(box):
    archive = box.drop()
    box.worker._remember(bad=[fingerprint(archive)])
    box.worker = box.new_worker()
    box.tick()
    box.tick(31)
    assert box.commands == [["index"]] and box.status["state"] == "idle"


@pytest.mark.parametrize("value", ['["a", "b", "c"]', '["a", 1, Infinity]', "[1]", "7", "x"])
def test_a_strange_note_about_the_last_archive_is_ignored(box, value):
    box.drop()
    box.tick()
    box.tick(31)
    with closing(sqlite3.connect(box.root / "state" / "catalog.sqlite")) as db:
        db.execute("UPDATE meta SET value = ? WHERE key = 'last_export'", (value,))
        db.commit()
    box.worker = box.new_worker()
    box.tick()
    box.tick(31)
    assert len(box.commands) == 2 and box.status["state"] == "idle"


def test_a_storage_that_hangs_has_a_time_limit(box, monkeypatch):
    use_upload(box)
    seen = []

    class Slow(RcloneBackend):
        def stat(self, rel):
            seen.append((self.stat_timeout_s, box.status["state"]))
            raise StorageError("timed out")

    monkeypatch.setattr("vkbackup.worker.create_backends", lambda _cfg: (Slow("x:y"),) * 2)
    box.tick()
    assert seen == [(30.0, "restoring")]


def test_a_command_by_hand_is_noticed(box):
    box.tick()
    with state_lock(box.root / "state"):
        box.tick()
    config = str(box.root / "vkbackup.toml")
    subprocess.run(
        [sys.executable, "-m", "vkbackup", "-c", config, "index"],
        env={**os.environ, "VKBACKUP_EXPORT": str(box.archive)},
        check=True,
    )
    box.tick()
    assert box.status["state"] == "idle" and box.status["counts"]["messages"] == 6


def bad_archive(path):
    """The last page of a chat cannot be read."""
    chats = {fx.ALICE: ("Alice", [Msg(n, "7:00:00 am on 4 Apr 2022") for n in range(500, 700)])}
    data = fx.build(path, chats).read_bytes()
    middle = data.rindex(b"7:00:00")
    path.write_bytes(data[:middle] + b"9" + data[middle + 1 :])


def test_a_bad_archive_never_makes_half_an_import_publishable(project, monkeypatch):
    bad = project.root / "bad.zip"
    bad_archive(bad)
    project.run("index")
    with closing(sqlite3.connect(project.root / "state" / "catalog.sqlite")) as db:
        db.execute("INSERT INTO meta VALUES('import_running', '1')")  # an earlier one was cut off
        db.commit()
    monkeypatch.setenv("VKBACKUP_EXPORT", str(bad))
    assert project.run("index") == 4
    assert project.sql("SELECT COUNT(*) FROM meta WHERE key = 'import_running'") == [(1,)]
    assert project.sql("SELECT COUNT(*) FROM messages") == [(6,)]  # no half of a chat


def test_a_bad_first_archive_does_not_decide_the_account(project, monkeypatch):
    bad = project.root / "bad.zip"
    bad_archive(bad)
    with monkeypatch.context() as patch:
        patch.setenv("VKBACKUP_EXPORT", str(bad))
        assert project.run("index") == 4
    assert project.sql("SELECT key FROM meta WHERE key IN ('owner_id', 'import_running')") == []
    assert project.run("index") == 0


def test_a_bad_archive_does_not_block_what_is_there(box):
    box.drop()
    box.tick()
    box.tick(31)
    bad = box.inbox / "bad.zip"
    chats = {fx.ALICE: ("Alice", [Msg(n, "7:00:00 am on 4 Apr 2022") for n in range(500, 700)])}
    fx.build(bad, chats)
    data = bad.read_bytes()
    middle = data.rindex(b"7:00:00")
    bad.write_bytes(data[:middle] + b"9" + data[middle + 1 :])
    os.utime(bad, (time.time() + 1, time.time() + 1))
    box.tick()
    box.tick(31)
    assert (box.status["state"], box.status["error"]) == ("failed", "archive")
    bad.unlink()
    assert box.project.run("publish") == 0
    box.tick()
    assert box.status["state"] == "idle"


def test_a_lost_catalog_is_imported_again(box):
    box.drop()
    box.tick()
    box.tick(31)
    for path in (box.root / "state").glob("catalog.sqlite*"):
        path.unlink()
    box.tick(1)
    box.tick(31)
    assert box.commands == [["index"], ["index"]] and box.status["state"] == "idle"


def test_after_an_older_catalog_is_restored_the_newest_archive_is_used(box):
    use_upload(box)
    box.drop()
    box.tick()
    box.tick(31)
    stored = box.project.store / "catalog" / "catalog.sqlite"
    older = stored.read_bytes()
    newer = box.inbox / "newer.zip"
    fx.build(newer, {fx.ALICE: ("Alice", [Msg(9, "7:00:00 am on 4 Apr 2022")])})
    os.utime(newer, (time.time() + 1, time.time() + 1))
    box.tick()
    box.tick(31)
    assert box.status["counts"]["messages"] == 7
    stored.write_bytes(older)
    for path in (box.root / "state").glob("catalog.sqlite*"):
        path.unlink()
    box.worker = box.new_worker()
    box.tick()
    box.tick(31)
    assert box.status["counts"]["messages"] == 7


def test_an_archive_from_the_future_does_not_block_others(box):
    future = box.drop("future.zip")
    os.utime(future, (time.time() + 10**7, time.time() + 10**7))
    box.tick()
    box.tick(31)
    future.unlink()
    fx.build(box.inbox / "b.zip", {fx.ALICE: ("Alice", [Msg(9, "7:00:00 am on 4 Apr 2022")])})
    for _ in range(4):
        box.tick(31)
    assert box.commands == [["index"], ["index"]]
    assert box.status["counts"]["messages"] == 7


def test_an_import_by_hand_does_not_count_for_the_archive(box, monkeypatch):
    """`index` of another file ends while the one of the worker is refused."""
    other = fx.build(
        box.root / "other.zip", {fx.ALICE: ("Alice", [Msg(1, "7:00:00 am on 4 Apr 2022")])}
    )
    os.utime(other, (1, 1))
    original = Worker._run

    def refused(worker, *args, **more):
        if args[0] != "index":
            return original(worker, *args, **more)
        monkeypatch.setenv("VKBACKUP_EXPORT", str(other))
        assert box.project.run("index") == 0
        monkeypatch.delenv("VKBACKUP_EXPORT")
        return 1

    with monkeypatch.context() as patch:
        patch.setattr(Worker, "_run", refused)
        box.drop()
        box.tick()
        box.tick(31)
        assert box.status["error"] == "import"
    box.tick(31)
    assert box.commands[-1] == ["index"] and box.status["state"] == "idle"


def test_pauses_grow_to_an_hour(box):
    pauses = []
    for _ in range(12):
        box.worker._pause("x")
        pauses.append(box.worker._pauses["x"][0] - box.now)
    assert pauses[:3] == [30, 60, 120] and pauses[-1] == 3600


def test_a_command_is_asked_to_stop_first(box, monkeypatch):
    code = "import signal, sys, time; signal.signal(15, lambda *_: sys.exit(7)); time.sleep(60)"
    replace_command(monkeypatch, "index", code)
    monkeypatch.setattr("vkbackup.worker._STATUS_INTERVAL_S", 0.2)
    threading.Timer(1.5, box.worker.stop.set).start()
    assert box.worker._run("index", state="importing") == 7


def test_the_last_run_does_not_depend_on_the_clock(project):
    project.run("index")
    catalog = Catalog(project.root / "state" / "catalog.sqlite")
    catalog.start_run("20000101T000000Z-aaaaaa", "verify", {})
    catalog.db.execute("UPDATE runs SET started_at = '2000' WHERE command = 'verify'")
    assert catalog.last_run()[1] == "verify"
    catalog.close()


def test_a_short_lock_is_waited_for(tmp_path):
    held, release = threading.Event(), threading.Event()

    def hold():
        with state_lock(tmp_path):
            held.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(5)
    threading.Timer(0.3, release.set).start()
    with state_lock(tmp_path):
        pass
    thread.join()


@pytest.mark.parametrize("command", ["index", "restore-catalog"])
def test_sigterm_is_a_clean_end(project, monkeypatch, command):
    def interrupted(*_args):
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(5)

    # Without a handler of vkbackup, this one is called instead of ending the tests.
    missed = []
    previous = signal.signal(signal.SIGTERM, lambda *_: missed.append(1))
    monkeypatch.setattr("vkbackup.cli.index_export", interrupted)
    monkeypatch.setattr("vkbackup.cli.restore", interrupted)
    try:
        assert project.run(command) == 2 and not missed
    finally:
        signal.signal(signal.SIGTERM, previous)


def test_sigterm_lets_fetch_finish_the_current_file(project, media, monkeypatch):
    project.run("index")
    original, started = Fetcher._process, []

    def process(self, *args):
        started.append(1)
        os.kill(os.getpid(), signal.SIGTERM)
        return original(self, *args)

    missed = []
    previous = signal.signal(signal.SIGTERM, lambda *_: missed.append(1))
    try:
        with monkeypatch.context() as patch:
            patch.setattr(Fetcher, "_process", process)
            assert project.run("fetch") == 2 and not missed
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert len(started) == 1 and project.statuses()["verified"] == 1  # finished and stored
    assert project.run("fetch") == 0 and project.statuses()["verified"] == 4


def test_a_failed_write_leaves_no_file(tmp_path, monkeypatch):
    def full(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("vkbackup.util.os.replace", full)
    with pytest.raises(OSError, match="No space"):
        write_json_atomic(tmp_path / "status.json", {})
    assert not list(tmp_path.iterdir())


def test_a_run_that_was_killed_is_not_shown_as_running(project):
    project.run("index")
    catalog = Catalog(project.root / "state" / "catalog.sqlite")
    catalog.start_run("20200101T000000Z-aaaaaa", "fetch", {})
    catalog.close()
    project.run("index")
    rows = dict(project.sql("SELECT run_id, status FROM runs"))
    assert rows["20200101T000000Z-aaaaaa"] == "interrupted"


def test_stops_on_sigterm_and_imports_again_after_a_restart(box):
    """The real process, stopped in the middle of an import."""
    many = {
        2_000_000_001 + n: (f"Chat {n}", [Msg(n * 100 + i, "7:00:00 am on 4 Apr 2022") for i in range(50)])
        for n in range(1, 400)
    }  # fmt: skip
    fx.build(box.inbox / "big.zip", many)
    path = box.root / "vkbackup.toml"
    path.write_text(path.read_text().replace("settle_s = 30", "settle_s = 0"))
    command = [sys.executable, "-m", "vkbackup", "-c", str(path), "worker"]
    # A fast computer would finish the import before the worker notices the stop.
    slow = box.root / "slow"
    slow.mkdir()
    (slow / "sitecustomize.py").write_text(
        "import time\n"
        "from vkbackup import progress\n"
        "original = progress.report\n"
        "def report(*args):\n"
        "    time.sleep(0.02)\n"
        "    original(*args)\n"
        "progress.report = report\n"
    )
    paths = [str(slow), *filter(None, [os.environ.get("PYTHONPATH")])]
    slowly = {**os.environ, "PYTHONPATH": os.pathsep.join(paths)}

    def wait_for(process, *states):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                if box.status["state"] in states:
                    return
            except (OSError, ValueError):
                pass
            assert process.poll() is None
            time.sleep(0.02)
        raise AssertionError(f"never {states}")

    process = subprocess.Popen(command, cwd=box.root, env=slowly)
    try:
        wait_for(process, "importing")
        process.send_signal(signal.SIGTERM)
        assert process.wait(20) == 0
        assert not (box.root / "out" / "catalog.sqlite").exists()
        process = subprocess.Popen(command, cwd=box.root)
        wait_for(process, "idle")
        assert box.status["counts"]["conversations"] == 399
        process.send_signal(signal.SIGTERM)
        assert process.wait(20) == 0
    finally:
        process.kill()


def test_worker_needs_its_settings(project, capsys):
    assert project.run("worker") == 3
    assert "worker.import_dir" in capsys.readouterr().err
