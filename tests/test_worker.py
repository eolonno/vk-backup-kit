"""The worker: imports archives from a folder and tells the web app what is going on."""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests import fake_export as fx
from tests.conftest import Project
from tests.fake_export import Msg
from vkbackup.catalog import Catalog
from vkbackup.config import load_config
from vkbackup.locking import state_lock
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
    assert box.status["state"] == "failed" and box.status["error"] == "import"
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

    process = subprocess.Popen(command, cwd=box.root)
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
