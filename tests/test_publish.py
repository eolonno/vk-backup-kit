"""Publishing the catalog for the web app, and bringing it back from the storage."""

from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing, nullcontext
from pathlib import Path

import pytest

from tests.conftest import VOICE, A, B, C, Project, damage, jpeg
from vkbackup import cli
from vkbackup.catalog import Catalog, is_damage
from vkbackup.errors import StorageError
from vkbackup.publish import _problem
from vkbackup.storage import FileStat, LocalBackend

REMOTE = "catalog/catalog.sqlite"


def configure(project: Project, text: str) -> None:
    project.configure()
    path = project.root / "vkbackup.toml"
    path.write_text(f"{path.read_text()}\n[publish]\n{text}\n")


@pytest.fixture
def published(project):
    configure(project, 'path = "out/catalog.sqlite"')
    return project.root / "out" / "catalog.sqlite"


def count(path: Path, table: str = "messages") -> int:
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
    try:
        return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        db.close()


def test_every_run_publishes_a_complete_copy(project, media, published):
    assert project.run("index") == 0
    assert count(published) == 6 and count(published, "stored") == 0
    assert project.run("fetch") == 0
    assert count(published, "stored") == 3
    assert [p.name for p in published.parent.iterdir()] == ["catalog.sqlite"]  # one file, no WAL
    assert published.stat().st_mode & 0o777 == 0o600
    db = sqlite3.connect(published)
    assert db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    assert db.execute("SELECT status FROM runs WHERE command = 'fetch'").fetchall() == [("done",)]
    db.close()


def test_a_reader_keeps_the_copy_it_has_open(project, media, published):
    project.run("index")
    reader = sqlite3.connect(f"{published.as_uri()}?mode=ro", uri=True)
    assert reader.execute("SELECT COUNT(*) FROM stored").fetchone() == (0,)
    project.run("fetch")
    assert reader.execute("SELECT COUNT(*) FROM stored").fetchone() == (0,)
    reader.close()
    assert count(published, "stored") == 3


def test_a_paused_run_is_published_too(project, web, published):
    web.add(B, status=500)
    web.add(VOICE, status=500)
    web.add(A, jpeg("red"))
    web.add(C, jpeg("red"))
    project.run("index")
    assert project.run("fetch") == 2
    assert count(published, "results") > 0


def test_a_failed_publish_keeps_the_old_copy_and_is_reported(
    project,
    media,
    published,
    monkeypatch,
    capsys,
):
    project.run("index")
    before = published.read_bytes()
    with monkeypatch.context() as patch:
        original = Path.replace

        def fail(self, target):
            if target == published:
                raise OSError("disk full")
            return original(self, target)

        patch.setattr(Path, "replace", fail)
        assert project.run("fetch") == 1
    assert "could not be published" in capsys.readouterr().err
    assert published.read_bytes() == before and len(list(published.parent.iterdir())) == 1
    assert project.statuses()["verified"] == 4  # the run itself is kept
    assert project.metrics["status"] == "done"
    assert project.run("publish") == 0
    assert count(published, "stored") == 3


def test_half_an_import_is_not_published(project, published, monkeypatch):
    original, calls = Catalog.upsert_conversation, []

    def stop(self, *args, **more):
        calls.append(args)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return original(self, *args, **more)

    with monkeypatch.context() as patch:
        patch.setattr(Catalog, "upsert_conversation", stop)
        assert project.run("index") == 2
    assert not published.exists()
    assert project.run("publish") == 1
    assert project.run("index") == 0
    assert count(published, "conversations") == 4


def test_publish_needs_a_target(project, capsys):
    project.run("index")
    assert project.run("publish") == 3
    assert "publish.path" in capsys.readouterr().err


# -- upload and restore -----------------------------------------------------------------


def lose_the_state(project: Project) -> None:
    (project.root / "state").rename(project.root / "lost")


def test_upload_and_restore(project, media, capsys):
    configure(project, "upload = true")
    project.run("index")
    assert project.run("fetch") == 0
    assert count(project.store / REMOTE, "stored") == 3
    lose_the_state(project)
    calls = len(media.calls)
    assert project.run("restore-catalog") == 0
    assert project.statuses()["verified"] == 4
    assert project.run("fetch") == 0 and len(media.calls) == calls
    capsys.readouterr()
    assert project.run("restore-catalog") == 1
    assert "already" in capsys.readouterr().err


def test_a_new_catalog_never_replaces_an_unknown_one(project, media, capsys):
    configure(project, "upload = true")
    project.run("index")
    project.run("fetch")
    before = (project.store / REMOTE).read_bytes()
    lose_the_state(project)
    capsys.readouterr()
    assert project.run("index") == 1
    assert "restore-catalog" in capsys.readouterr().err
    assert (project.store / REMOTE).read_bytes() == before


def test_a_deleted_catalog_does_not_replace_the_stored_one(project, media):
    """Other files in the state folder must not vouch for a new catalog."""
    configure(project, "upload = true")
    project.run("index")
    project.run("fetch")
    before = (project.store / REMOTE).read_bytes()
    for path in (project.root / "state").glob("catalog.sqlite*"):
        path.unlink()
    assert project.run("index") == 1
    assert project.run("publish") == 1
    assert (project.store / REMOTE).read_bytes() == before


def test_a_second_computer_that_went_on_is_not_overwritten(project, media):
    configure(project, "upload = true")
    state, first = project.root / "state", project.root / "first"
    project.run("index")
    state.rename(first)
    assert project.run("restore-catalog") == 0
    assert project.run("fetch") == 0
    newer = (project.store / REMOTE).read_bytes()
    state.rename(project.root / "second")
    first.rename(state)
    assert project.run("publish") == 1
    assert (project.store / REMOTE).read_bytes() == newer
    state.rename(first)
    (project.root / "second").rename(state)
    assert project.run("publish") == 0  # the one that went on may


def test_a_failed_upload_does_not_open_the_door(project, media, monkeypatch):
    configure(project, "upload = true")
    project.run("index")

    def fail(self, local, rel, sha256=None):
        raise StorageError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(LocalBackend, "put", fail)
        assert project.run("publish") == 1
    other = sqlite3.connect(project.root / "other.sqlite")
    other.execute("CREATE TABLE precious(x)")
    other.execute("PRAGMA application_id = 77")
    other.commit()
    other.close()
    foreign = (project.root / "other.sqlite").read_bytes()
    (project.store / REMOTE).write_bytes(foreign)
    assert project.run("publish") == 1
    assert (project.store / REMOTE).read_bytes() == foreign


def test_something_else_at_the_path_is_kept(project):
    configure(project, "upload = true")
    target = project.store / REMOTE
    target.parent.mkdir(parents=True)
    target.write_bytes(b"my notes")
    assert project.run("index") == 1
    assert target.read_bytes() == b"my notes"


def test_going_back_to_an_earlier_storage(project, media):
    configure(project, "upload = true")
    path = project.root / "vkbackup.toml"
    first = path.read_text()
    project.run("index")
    path.write_text(first.replace("upload = true", 'upload = true\nremote_path = "b/c.sqlite"'))
    assert project.run("publish") == 0
    path.write_text(first)
    assert project.run("publish") == 0


def test_an_id_that_is_set_later_does_not_stop_uploads(project, media):
    configure(project, "upload = true")
    path = project.root / "vkbackup.toml"
    project.run("index")
    path.write_text(path.read_text().replace("[storage]", '[storage]\nid = "mine"'))
    assert project.run("publish") == 0


@pytest.mark.parametrize("path", ["backup/catalog/catalog.sqlite", "link/catalog.sqlite"])
def test_the_path_cannot_be_the_copy_in_the_storage(project, media, path, capsys):
    configure(project, "upload = true")
    project.run("index")
    project.run("fetch")
    before = (project.store / REMOTE).read_bytes()
    lose_the_state(project)
    (project.root / "link").symlink_to(project.store / "catalog")
    configure(project, f'path = "{path}"')
    assert project.run("index") == 1
    assert "publish.path" in capsys.readouterr().err
    assert (project.store / REMOTE).read_bytes() == before


def test_the_path_cannot_be_the_stored_copy_under_another_name(project, media, capsys):
    """One file with two names, as with a bind mount."""
    configure(project, "upload = true")
    project.run("index")
    before = (project.store / REMOTE).read_bytes()
    (project.root / "out").mkdir()
    (project.root / "out" / "catalog.sqlite").hardlink_to(project.store / REMOTE)
    configure(project, 'path = "out/catalog.sqlite"')
    assert project.run("publish") == 3
    assert "publish.path" in capsys.readouterr().err
    assert (project.store / REMOTE).read_bytes() == before


def test_the_path_cannot_be_the_place_of_the_first_stored_copy(project, capsys):
    (project.store / "catalog").mkdir(parents=True)
    (project.root / "link").symlink_to(project.store / "catalog")
    configure(project, 'path = "link/catalog.sqlite"')
    assert project.run("index") == 1
    assert "publish.path" in capsys.readouterr().err
    assert not (project.store / REMOTE).exists()


@pytest.mark.parametrize("storage", [{"options": ""}, {"backend": "missing-plugin"}])
def test_a_copy_for_the_web_app_needs_no_storage(project, published, storage):
    text = (project.root / "vkbackup.toml").read_text()
    section = text[text.index("[publish]") :]
    project.configure(**storage)
    path = project.root / "vkbackup.toml"
    path.write_text(f"{path.read_text()}\n{section}")
    assert project.run("index") == 0
    assert project.run("publish") == 0
    assert count(published) == 6


def test_an_upload_without_a_storage_is_an_error(project, capsys):
    configure(project, 'path = "out/catalog.sqlite"')
    assert project.run("index") == 0
    project.configure(options="")
    path = project.root / "vkbackup.toml"
    path.write_text(f'{path.read_text()}\n[publish]\npath = "out/catalog.sqlite"\nupload = true\n')
    capsys.readouterr()
    assert project.run("publish") == 3
    assert "storage" in capsys.readouterr().err


@pytest.mark.parametrize("folder", ["backup/catalog", "out"])
def test_a_folder_that_cannot_be_read_is_no_crash(project, web, published, monkeypatch, folder):
    """The tests may run as root, so the refusal is simulated."""
    web.add(A, status=500)
    web.add(B, status=500)
    web.add(C, status=500)
    web.add(VOICE, status=500)
    assert project.run("index") == 0
    denied, original = project.root / folder, os.stat

    def stat(path, *args, **more):
        if isinstance(path, str | Path) and Path(path).parent == denied:
            raise PermissionError(13, "Permission denied")
        return original(path, *args, **more)

    monkeypatch.setattr(os, "stat", stat)
    assert project.run("fetch") == 2  # paused, and not hidden by the publishing
    if folder != "out":
        assert project.run("publish") == 0


def interrupt_an_upload(project, monkeypatch):
    def fail(self, local, rel, sha256=None):
        raise StorageError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(LocalBackend, "put", fail)
        assert project.run("publish") == 1


def test_an_interrupted_upload_allows_nothing_at_another_place(project, media, monkeypatch):
    configure(project, "upload = true")
    project.run("index")
    interrupt_an_upload(project, monkeypatch)
    notes = project.store / "notes.txt"
    notes.write_bytes(b"my notes " * 50)
    configure(project, 'upload = true\nremote_path = "notes.txt"')
    assert project.run("publish") == 1
    assert notes.read_bytes() == b"my notes " * 50


def test_an_interrupted_upload_allows_nothing_in_another_storage(
    project, media, monkeypatch, capsys
):
    configure(project, "upload = true")
    project.run("index")
    interrupt_an_upload(project, monkeypatch)
    other = project.root / "other" / REMOTE
    other.parent.mkdir(parents=True)
    other.write_bytes(b"my notes " * 50)
    path = project.root / "vkbackup.toml"
    path.write_text(path.read_text().replace('path = "backup"', 'path = "other"'))
    capsys.readouterr()
    assert project.run("publish") == 1
    assert "is not a catalog" in capsys.readouterr().err
    assert other.read_bytes() == b"my notes " * 50


def test_an_interrupted_upload_does_not_record_the_storage(project, media, monkeypatch):
    """Its name can hold a password, and deleted rows can stay readable in the copies."""
    configure(project, "upload = true")
    project.run("index")
    interrupt_an_upload(project, monkeypatch)
    [(place,)] = project.sql("SELECT value FROM meta WHERE key = 'upload_pending'")
    assert str(project.store) not in place and REMOTE not in place


def test_a_restored_catalog_has_no_interrupted_upload(project, media, monkeypatch):
    configure(project, "upload = true")
    project.run("index")
    interrupt_an_upload(project, monkeypatch)
    pending = "SELECT COUNT(*) FROM meta WHERE key = 'upload_pending'"
    assert project.sql(pending) == [(1,)]
    assert project.run("publish") == 0
    assert project.sql(pending) == [(0,)]
    lose_the_state(project)
    assert project.run("restore-catalog") == 0
    assert project.sql(pending) == [(0,)]


@pytest.mark.parametrize("answer", ["unknown size", "empty read"])
def test_an_unclear_answer_of_the_storage_replaces_nothing(project, media, monkeypatch, answer):
    configure(project, "upload = true")
    project.run("index")
    interrupt_an_upload(project, monkeypatch)
    db = sqlite3.connect(project.store / REMOTE)
    db.execute("PRAGMA application_id = 77")
    db.close()
    before = (project.store / REMOTE).read_bytes()
    with monkeypatch.context() as patch:
        if answer == "unknown size":
            patch.setattr(LocalBackend, "stat", lambda self, rel: FileStat(rel, -1))
        else:
            patch.setattr(LocalBackend, "open_range", lambda *_: nullcontext(io.BytesIO()))
        assert project.run("publish") == 1
    assert (project.store / REMOTE).read_bytes() == before


def test_a_stored_catalog_without_an_id_is_kept(project, media):
    configure(project, "upload = true")
    project.run("index")
    db = sqlite3.connect(project.store / REMOTE)
    db.execute("PRAGMA application_id = 0")
    db.close()
    before = (project.store / REMOTE).read_bytes()
    assert project.run("publish") == 1
    assert (project.store / REMOTE).read_bytes() == before


def test_restore_reports_a_folder_it_cannot_read(project, monkeypatch, capsys):
    configure(project, "upload = true")

    def denied(self, rel):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(LocalBackend, "stat", denied)
    assert project.run("restore-catalog") == 1
    assert "could not be restored" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["publish", "verify"])
@pytest.mark.parametrize("table", ["message_text", "runs", "conversations"])
def test_a_damaged_catalog_replaces_nothing(project, media, table, command, capsys):
    configure(project, 'path = "out/catalog.sqlite"\nupload = true')
    project.run("index")
    project.run("fetch")
    copies = [project.root / "out" / "catalog.sqlite", project.store / REMOTE]
    before = [path.read_bytes() for path in copies]
    damage(project.root / "state" / "catalog.sqlite", table)
    capsys.readouterr()
    assert project.run(command) == 1
    assert [path.read_bytes() for path in copies] == before
    assert not list((project.root / "out").glob(".*.part"))
    if command == "publish":
        assert "damaged" in capsys.readouterr().err
    lose_the_state(project)
    assert project.run("restore-catalog") == 0
    assert project.sql("SELECT COUNT(*) FROM message_text") == [(count(copies[0], "message_text"),)]


@pytest.mark.parametrize("table", ["message_text", "conversations"])
def test_the_advice_without_a_stored_copy_works(project, media, published, table, capsys):
    project.run("index")
    project.run("fetch")
    good = published.read_bytes()
    own = project.root / "state" / "catalog.sqlite"
    damage(own, table)
    capsys.readouterr()
    assert project.run("publish") == 1
    message = capsys.readouterr().err
    assert "damaged" in message and str(published) in message
    assert "restore-catalog" not in message  # there is nothing to restore
    lose_the_state(project)
    own.parent.mkdir(exist_ok=True)
    own.write_bytes(good)
    assert project.run("verify") == 0
    assert project.statuses()["verified"] == 4


def failing(code: int, text: str) -> sqlite3.OperationalError:
    error = sqlite3.OperationalError(text)
    error.sqlite_errorcode = code
    return error


def test_a_locked_catalog_is_not_called_damaged(project, monkeypatch, capsys):
    project.run("index")

    def locked(*_args):
        raise failing(sqlite3.SQLITE_BUSY, "database is locked")

    monkeypatch.setattr(Catalog, "start_run", locked)
    capsys.readouterr()
    assert project.run("verify") == 1
    message = capsys.readouterr().err
    assert "database is locked" in message and "damaged" not in message


@pytest.mark.parametrize("command", ["publish", "restore-catalog"])
def test_a_check_that_cannot_run_is_not_called_damage(project, monkeypatch, command, capsys):
    configure(project, "upload = true")
    project.run("index")
    before = (project.store / REMOTE).read_bytes()
    if command == "restore-catalog":
        lose_the_state(project)

    def unreadable(_path):
        raise failing(sqlite3.SQLITE_IOERR_READ, "disk I/O error")

    monkeypatch.setattr("vkbackup.publish._problem", unreadable)
    capsys.readouterr()
    assert project.run(command) == 1
    message = capsys.readouterr().err
    assert "disk I/O error" in message and "damaged" not in message
    if command == "restore-catalog":
        assert "could not be restored" in message
    assert (project.store / REMOTE).read_bytes() == before


def test_damage_is_recognised_by_its_detailed_code():
    assert is_damage(failing(sqlite3.SQLITE_CORRUPT_INDEX, "malformed"))
    assert not is_damage(failing(sqlite3.SQLITE_IOERR_READ, "disk I/O error"))
    assert not is_damage(sqlite3.OperationalError("raised by Python itself"))


def test_a_failed_first_import_has_only_its_own_error(project, published, capsys):
    (project.root / "Archive.zip").write_bytes(b"broken")
    assert project.run("index") == 4
    assert "catalog is empty" not in capsys.readouterr().err


def test_the_check_tells_damage_from_other_errors(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        _problem(tmp_path / "missing.sqlite")
    (tmp_path / "text").write_bytes(b"not a database" * 100)
    assert "damaged" in _problem(tmp_path / "text")


def test_damage_during_a_paused_run_does_not_hide_the_pause(project, web, published, monkeypatch):
    for url in (A, B, C, VOICE):
        web.add(url, status=500)
    project.run("index")
    original = Catalog.finish_run

    def finish(self, *args):
        original(self, *args)
        monkeypatch.setattr(Catalog, "totals", broken)

    def broken(_self):
        raise failing(sqlite3.SQLITE_CORRUPT, "database disk image is malformed")

    monkeypatch.setattr(Catalog, "finish_run", finish)
    assert project.run("fetch") == 2


def test_the_advice_never_loses_newer_results(project, media, monkeypatch, capsys):
    """The upload failed, so only the copy for the web app has the downloads."""
    configure(project, 'path = "out/catalog.sqlite"\nupload = true')
    published = project.root / "out" / "catalog.sqlite"
    project.run("index")

    def fail(self, local, rel, sha256=None):
        raise StorageError("offline")

    with monkeypatch.context() as patch:
        original = LocalBackend.put
        patch.setattr(
            LocalBackend,
            "put",
            lambda self, local, rel, sha256=None: (
                fail(self, local, rel) if rel == REMOTE else original(self, local, rel, sha256)
            ),
        )
        assert project.run("fetch") == 1
    good = published.read_bytes()
    own = project.root / "state" / "catalog.sqlite"
    damage(own, "message_text")
    capsys.readouterr()
    assert project.run("publish") == 1
    message = capsys.readouterr().err
    assert str(published) in message and "save it first" in message
    lose_the_state(project)
    own.parent.mkdir(exist_ok=True)
    own.write_bytes(good)
    assert project.run("verify") == 0
    assert project.statuses()["verified"] == 4
    assert count(project.store / REMOTE, "stored") == 3


@pytest.mark.parametrize("place", ["conversations", "header"])
@pytest.mark.parametrize("command", ["verify", "publish", "status"])
def test_every_command_gives_the_advice(project, media, published, place, command, capsys):
    project.run("index")
    own = project.root / "state" / "catalog.sqlite"
    if place == "header":
        own.write_bytes(b"\xff" * 4096 + own.read_bytes()[4096:])
    else:
        damage(own, place)
    capsys.readouterr()
    assert project.run(command) == 1
    message = capsys.readouterr().err
    assert "damaged" in message and str(published) in message


def test_a_failed_end_of_a_run_leaves_nothing_open(project, published, monkeypatch, capsys):
    """An open transaction would let the publishing wait for itself, forever."""
    project.run("index")
    original, seen = cli.publish, []

    def finish(self, *_args):
        self.db.execute("DELETE FROM runs")
        raise failing(sqlite3.SQLITE_CORRUPT, "database disk image is malformed")

    def publish(cfg, catalog):
        seen.append(catalog.db.in_transaction)
        if not seen[-1]:
            original(cfg, catalog)

    monkeypatch.setattr(Catalog, "finish_run", finish)
    monkeypatch.setattr(cli, "publish", publish)
    assert project.run("verify") == 1
    assert seen == [False]
    assert "the catalog is damaged" in capsys.readouterr().err
    assert project.metrics["exit_code"] == 1 and "not recorded" in project.metrics["status"]


@pytest.mark.parametrize("paused", [True, False])
def test_a_full_disk_at_the_end_is_no_crash(project, web, published, monkeypatch, paused, capsys):
    for url in (A, B, C, VOICE):
        web.add(url, status=500) if paused else web.add(url, jpeg("red"))
    project.run("index")

    def full(*_args, **_more):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cli, "write_json_atomic", full)
    assert project.run("fetch") == (2 if paused else 1)
    assert "No space left" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["status", "publish", "index"])
def test_advice_with_a_folder_that_cannot_be_read(project, published, monkeypatch, command, capsys):
    project.run("index")
    own = project.root / "state" / "catalog.sqlite"
    if command == "index":
        own.write_bytes(b"")
    else:
        damage(own, "conversations")
    original = os.stat

    def stat(path, *args, **more):
        if isinstance(path, str | Path) and Path(path).parent == published.parent:
            raise PermissionError(13, "Permission denied")
        return original(path, *args, **more)

    monkeypatch.setattr(os, "stat", stat)
    capsys.readouterr()
    assert project.run(command) == 1
    assert "damaged" in capsys.readouterr().err


def test_the_advice_skips_a_damaged_copy(project, media, capsys):
    configure(project, 'path = "out/catalog.sqlite"\nupload = true')
    published = project.root / "out" / "catalog.sqlite"
    project.run("index")
    project.run("fetch")
    damage(project.root / "state" / "catalog.sqlite", "conversations")
    damage(published, "messages")
    capsys.readouterr()
    assert project.run("publish") == 1
    message = capsys.readouterr().err
    assert "restore-catalog" in message and f"{published} is damaged too" in message
    lose_the_state(project)
    assert project.run("restore-catalog") == 0
    assert project.run("publish") == 0
    assert project.statuses()["verified"] == 4


def test_with_two_copies_the_advice_names_both(project, capsys):
    """Which one is newer depends on what was switched on before."""
    configure(project, 'path = "out/catalog.sqlite"\nupload = true')
    project.run("index")
    damage(project.root / "state" / "catalog.sqlite", "conversations")
    capsys.readouterr()
    assert project.run("publish") == 1
    message = capsys.readouterr().err
    assert str(project.root / "out" / "catalog.sqlite") in message and "restore-catalog" in message


@pytest.mark.parametrize("copy", ["damaged", "missing"])
def test_the_advice_with_upload_works_if_nothing_was_stored(project, capsys, copy):
    configure(project, 'path = "out/catalog.sqlite"\nupload = true')
    published = project.root / "out" / "catalog.sqlite"
    project.run("index")
    (project.store / REMOTE).unlink()
    damage(project.root / "state" / "catalog.sqlite", "conversations")
    if copy == "damaged":
        damage(published, "messages")
    else:
        published.unlink()
    capsys.readouterr()
    assert project.run("publish") == 1
    message = capsys.readouterr().err
    assert "restore-catalog" in message and "If nothing is stored there" in message
    assert (f"{published} is damaged too" in message) == (copy == "damaged")
    lose_the_state(project)
    assert project.run("restore-catalog") == 1
    assert project.run("index") == 0 and count(published) == 6


@pytest.mark.parametrize("size", [0, 511])
def test_two_cut_off_files_are_a_new_start(project, published, size):
    """There is nothing to save in a file that is shorter than one page."""
    project.run("index")
    start = published.read_bytes()[:size]
    lose_the_state(project)
    (project.root / "state").mkdir(exist_ok=True)
    (project.root / "state" / "catalog.sqlite").write_bytes(b"")
    published.write_bytes(start)
    assert project.run("index") == 0
    assert count(published) == 6


def test_the_catalog_is_not_called_its_own_copy(project, capsys):
    configure(project, 'path = "state/catalog.sqlite"')
    project.run("index")
    damage(project.root / "state" / "catalog.sqlite", "conversations")
    capsys.readouterr()
    assert project.run("status") == 1
    assert "save it first" not in capsys.readouterr().err


@pytest.mark.parametrize("size", [1, 99])
def test_a_cut_off_file_does_not_replace_a_good_copy(project, published, size):
    project.run("index")
    good = published.read_bytes()
    lose_the_state(project)
    (project.root / "state").mkdir(exist_ok=True)
    (project.root / "state" / "catalog.sqlite").write_bytes(good[:size])
    assert project.run("index") == 1
    assert published.read_bytes() == good


@pytest.mark.parametrize("publish", ["upload = true", 'path = "state/catalog.sqlite"'])
def test_an_empty_file_without_a_published_copy_is_a_new_start(project, publish, capsys):
    """Neither the stored copy, which is guarded by its id, nor the file itself counts."""
    configure(project, publish)
    (project.root / "state").mkdir(exist_ok=True)
    (project.root / "state" / "catalog.sqlite").write_bytes(b"")
    project.run("index")
    assert "damaged" not in capsys.readouterr().err
    with closing(sqlite3.connect(project.root / "state" / "catalog.sqlite")) as db:
        assert db.execute("SELECT COUNT(*) FROM messages").fetchone()[0] > 0


def test_a_cut_off_file_does_not_replace_a_copy_of_a_newer_version(project, published, capsys):
    project.run("index")
    with closing(sqlite3.connect(published)) as db:
        db.execute("PRAGMA user_version = 99")
        db.commit()
    good = published.read_bytes()
    lose_the_state(project)
    (project.root / "state").mkdir(exist_ok=True)
    (project.root / "state" / "catalog.sqlite").write_bytes(b"")
    capsys.readouterr()
    assert project.run("index") == 1
    assert published.read_bytes() == good
    assert "newer version" in capsys.readouterr().err


def test_metrics_do_not_claim_success_if_the_run_failed(project):
    project.configure()
    (project.root / "state").mkdir(exist_ok=True)
    (project.root / "state" / "runs").write_bytes(b"not a folder")
    assert project.run("index") == 1
    assert project.metrics["exit_code"] == 1 and project.metrics["status"] != "done"


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="needs /dev/full")
def test_a_log_file_on_a_full_disk_is_one_line(project, monkeypatch, capfd):
    project.configure()
    path = project.root / "vkbackup.toml"
    path.write_text(path.read_text().replace("[logging]\n", '[logging]\njson_file = "/dev/full"\n'))
    original = cli.index_export

    def talk(*args):
        for number in range(3):
            cli.log.info("line %d", number)
        return original(*args)

    monkeypatch.setattr(cli, "index_export", talk)
    assert project.run("index") == 0
    err = capfd.readouterr().err
    assert err.count("cannot write the log file") == 1 and "Traceback" not in err


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="needs /dev/full")
@pytest.mark.parametrize("redirect", ["2>/dev/full", "2>&-"])
def test_the_work_is_done_even_if_no_message_can_be_written(project, published, redirect):
    path = project.root / "vkbackup.toml"
    path.write_text(path.read_text().replace("[logging]\n", '[logging]\njson_file = "/dev/full"\n'))
    command = [sys.executable, "-m", "vkbackup", "-c", str(path), "index"]
    done = subprocess.run(
        ["sh", "-c", f'exec "$@" {redirect}', "sh", *command],
        stdout=subprocess.PIPE,
        text=True,
        timeout=60,
        check=False,
    )
    assert count(published) == 6
    assert "cannot write" not in done.stdout  # it may be read by a program


def test_a_log_file_that_cannot_be_opened_is_one_line(project, capsys):
    project.configure()
    (project.root / "file").write_bytes(b"not a folder")
    path = project.root / "vkbackup.toml"
    path.write_text(
        path.read_text().replace("[logging]\n", '[logging]\njson_file = "file/log.json"\n')
    )
    assert project.run("index") == 1
    assert "cannot open the log file" in capsys.readouterr().err


def test_both_metrics_files_say_that_one_is_missing(project):
    project.configure()
    (project.root / "metrics.json").mkdir()
    assert project.run("index") == 1
    (run,) = (project.root / "state" / "runs").glob("*.json")
    metrics = json.loads(run.read_text())
    assert metrics["exit_code"] == 1 and metrics["status"] != "done"


def test_metrics_keep_the_code_of_a_paused_run(project, web):
    for url in (A, B, C, VOICE):
        web.add(url, status=500)
    project.run("index")
    runs = project.root / "state" / "runs"
    runs.rename(project.root / "old")
    runs.write_bytes(b"not a folder")
    assert project.run("fetch") == 2
    assert project.metrics["exit_code"] == 2


def test_a_cut_off_file_does_not_replace_a_damaged_copy(project, published, capsys):
    """It may be all that is left, and most of it may be readable."""
    project.run("index")
    damage(published, "messages")
    left = published.read_bytes()
    lose_the_state(project)
    (project.root / "state").mkdir(exist_ok=True)
    (project.root / "state" / "catalog.sqlite").write_bytes(b"")
    capsys.readouterr()
    assert project.run("index") == 1
    assert published.read_bytes() == left
    message = capsys.readouterr().err
    assert str(published) in message and "damaged too" in message
    (project.root / "state" / "catalog.sqlite").unlink()  # as the message says
    assert project.run("index") == 0 and count(published) == 6


@pytest.mark.parametrize("paused", [True, False])
def test_a_progress_file_that_cannot_be_written_is_no_problem(project, web, paused):
    for url in (A, B, C, VOICE):
        web.add(url, status=500) if paused else web.add(url, jpeg("red"))
    project.run("index")
    (project.root / "state" / "progress.json").mkdir()
    assert project.run("fetch") == (2 if paused else 0)


def test_without_any_copy_the_advice_promises_none(project, capsys):
    project.run("index")
    damage(project.root / "state" / "catalog.sqlite", "conversations")
    capsys.readouterr()
    assert project.run("status") == 1
    message = capsys.readouterr().err
    assert "damaged" in message and "restore-catalog" not in message and "None" not in message


@pytest.mark.parametrize("command", ["index", "publish"])
def test_an_emptied_file_does_not_replace_a_good_copy(project, media, published, command, capsys):
    project.run("index")
    project.run("fetch")
    good = published.read_bytes()
    lose_the_state(project)
    (project.root / "state").mkdir(exist_ok=True)
    (project.root / "state" / "catalog.sqlite").touch()
    capsys.readouterr()
    assert project.run(command) == 1
    assert "damaged" in capsys.readouterr().err
    assert published.read_bytes() == good


def test_an_empty_file_without_a_copy_is_a_new_start(project):
    (project.root / "state").mkdir(exist_ok=True)
    (project.root / "state" / "catalog.sqlite").touch()
    assert project.run("index") == 0


@pytest.mark.parametrize("method", ["finish_run", "queue"])
@pytest.mark.parametrize("paused", [True, False])
def test_damage_at_the_end_of_a_run(project, web, published, monkeypatch, method, paused):
    """A pause stays a pause, and a run that could not be recorded is no success."""
    for url in (A, B, C, VOICE):
        web.add(url, status=500) if paused else web.add(url, jpeg("red"))
    project.run("index")
    original, calls = getattr(Catalog, method), []

    def broken(self, *args, **more):
        calls.append(1)
        if method == "queue" and len(calls) == 1:  # the first one is for the work itself
            return original(self, *args, **more)
        raise failing(sqlite3.SQLITE_CORRUPT, "database disk image is malformed")

    monkeypatch.setattr(Catalog, method, broken)
    assert project.run("fetch") == (2 if paused else 1)
    assert calls


@pytest.mark.parametrize("command", ["report", "publish"])
def test_an_error_shows_no_text_of_the_catalog(project, published, command, monkeypatch, capsys):
    project.run("index")
    db = sqlite3.connect(project.root / "state" / "catalog.sqlite")
    db.execute("UPDATE conversations SET title = CAST(X'536563726574FF' AS TEXT)")
    db.commit()
    db.close()
    if command == "publish":

        def totals(self):
            return {"conversations": self.db.execute("SELECT title FROM conversations").fetchall()}

        monkeypatch.setattr(Catalog, "totals", totals)
    capsys.readouterr()
    assert project.run(command) == 1
    shown = capsys.readouterr()
    assert "Secret" not in shown.err + shown.out and "cannot be read" in shown.err


def test_an_empty_catalog_is_not_published(project, capsys):
    configure(project, "upload = true")
    (project.root / "Archive.zip").write_bytes(b"broken")
    assert project.run("index") == 4
    assert project.run("publish") == 1
    assert "empty" in capsys.readouterr().err
    assert not (project.store / REMOTE).exists()


def test_the_stored_copy_is_private(project, media):
    configure(project, "upload = true")
    project.run("index")
    project.run("fetch")
    assert (project.store / REMOTE).stat().st_mode & 0o777 == 0o600
    photo = next(project.store.rglob("*.jpg"))
    assert photo.stat().st_mode & 0o044  # others are as before


@pytest.mark.parametrize(
    "path", ["state/catalog.sqlite", "state/../state/catalog.sqlite", "link/catalog.sqlite"]
)
def test_the_catalog_is_never_its_own_copy(project, path, capsys):
    configure(project, f'path = "{path}"')
    (project.root / "state").mkdir(exist_ok=True)
    (project.root / "link").symlink_to(project.root / "state")
    assert project.run("index") == 1
    assert "must not be the catalog itself" in capsys.readouterr().err
    assert project.sql("SELECT COUNT(*) FROM messages") == [(6,)]


def test_a_full_disk_is_noticed_before_the_copy(project, published, monkeypatch, capsys):
    usage = shutil.disk_usage(project.root)
    monkeypatch.setattr("vkbackup.publish.shutil.disk_usage", lambda _: usage._replace(free=1000))
    assert project.run("index") == 1
    assert "not enough free space" in capsys.readouterr().err
    assert not published.exists()


def test_files_of_a_killed_process_are_removed(project, published):
    published.parent.mkdir()
    old = published.with_name(".catalog.sqlite.0123abcd.part")
    old.write_bytes(b"x")
    project.run("index")
    assert not old.exists()


def test_restore_ignores_the_log_of_a_lost_catalog(project, media):
    configure(project, "upload = true")
    project.run("index")
    db = sqlite3.connect(project.root / "state" / "catalog.sqlite")
    db.execute("PRAGMA wal_autocheckpoint = 0")
    db.execute("DELETE FROM attachments")
    db.commit()
    log = (project.root / "state" / "catalog.sqlite-wal").read_bytes()
    db.close()
    assert log
    lose_the_state(project)
    (project.root / "state").mkdir()
    (project.root / "state" / "catalog.sqlite-wal").write_bytes(log)
    assert project.run("restore-catalog") == 0
    assert project.sql("SELECT COUNT(*) FROM attachments") == [(10,)]


def test_restore_reports_a_full_disk(project, media, monkeypatch, capsys):
    configure(project, "upload = true")
    project.run("index")
    lose_the_state(project)

    def full(self, rel, target):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(LocalBackend, "download", full)
    assert project.run("restore-catalog") == 1
    assert "could not be restored" in capsys.readouterr().err


def test_a_catalog_of_a_newer_version_is_not_restored(project, capsys):
    configure(project, "upload = true")
    project.run("index")
    db = sqlite3.connect(project.store / REMOTE)
    db.execute("PRAGMA user_version = 999")
    db.close()
    lose_the_state(project)
    assert project.run("restore-catalog") == 1
    assert "newer version" in capsys.readouterr().err


def test_an_interrupted_upload_is_repeated(project, media, monkeypatch):
    configure(project, "upload = true")
    project.run("index")
    original = LocalBackend.put

    def half(self, local, rel, sha256=None):
        if rel != REMOTE:
            return original(self, local, rel, sha256)
        (self.root / rel).write_bytes(b"half")
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(LocalBackend, "put", half)
        assert project.run("fetch") == 2
    assert project.run("publish") == 0
    assert count(project.store / REMOTE, "stored") == 3


@pytest.mark.parametrize("content", [b"", b"not a database" * 100])
def test_a_damaged_catalog_is_not_restored(project, content, capsys):
    configure(project, "upload = true")
    target = project.store / REMOTE
    target.parent.mkdir(parents=True)
    target.write_bytes(content)
    assert project.run("restore-catalog") == 1
    assert "damaged" in capsys.readouterr().err
    assert not (project.root / "state" / "catalog.sqlite").exists()
    assert not list((project.root / "state").glob("*.part"))


def test_restore_without_a_stored_catalog(project, capsys):
    configure(project, "upload = true")
    assert project.run("restore-catalog") == 1
    assert "no catalog" in capsys.readouterr().err


def test_only_the_published_copy_is_uploaded_if_there_is_one(project, media):
    configure(project, 'path = "out/catalog.sqlite"\nupload = true')
    assert project.run("index") == 0
    assert (project.root / "out" / "catalog.sqlite").read_bytes() == (
        project.store / REMOTE
    ).read_bytes()
    assert not list((project.root / "state").glob("*.part"))


def test_help_lists_the_commands(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert "publish" in out and "restore-catalog" in out
