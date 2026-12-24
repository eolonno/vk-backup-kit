"""Publishing the catalog for the web app, and bringing it back from the storage."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from tests.conftest import VOICE, A, B, C, Project, jpeg
from vkbackup import cli
from vkbackup.catalog import Catalog
from vkbackup.storage import LocalBackend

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

    def stop(self, *args):
        calls.append(args)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return original(self, *args)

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


def test_a_catalog_changed_by_someone_else_is_not_replaced(project, media):
    configure(project, "upload = true")
    project.run("index")
    other = project.store / REMOTE
    other.write_bytes(other.read_bytes() + b"more")
    before = other.read_bytes()
    assert project.run("fetch") == 1
    assert other.read_bytes() == before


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


def test_the_upload_record_has_no_secrets(project, media):
    configure(project, "upload = true")
    project.run("index")
    record = json.loads((project.root / "state" / "uploaded.json").read_text())
    assert record.keys() == {"storage", "path", "size", "pending"} and not record["pending"]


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
