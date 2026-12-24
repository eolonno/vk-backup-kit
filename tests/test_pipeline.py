"""End-to-end runs of the command line against a synthetic export and a fake network."""

from __future__ import annotations

import csv
import json
import re
import shutil
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

from tests import fake_export as fx
from tests.conftest import CDN, jpeg
from vkbackup import cli
from vkbackup.catalog import Catalog
from vkbackup.session import CHECK_URL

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


def test_full_run(project, media, capsys):
    assert project.run("index") == 0
    assert (project.root / "state").stat().st_mode & 0o077 == 0
    assert project.run("plan") == 0
    assert "to fetch: 4 items" in capsys.readouterr().out and not media.calls
    assert project.run("fetch") == 0

    assert project.statuses() == {
        "verified": 4, "auth_required": 3, "external": 1, "placeholder": 2,
    }  # fmt: skip
    objects = [f for f in project.files("objects") if not f.endswith(".xmp")]
    assert len(objects) == 3  # the repeated picture is stored once
    assert len([f for f in project.files("objects") if f.endswith(".xmp")]) == 3
    folders = [f.split("/")[0] for f in project.files("enriched")]
    assert sorted(folders) == ["DMs and Saved Messages"] * 2 + ["Team_ A_B"]
    assert not [p for p in (project.root / "state" / "spool").rglob("*") if p.is_file()]

    enriched = next((project.store / "enriched" / "Team_ A_B").iterdir())
    with Image.open(enriched) as image:  # dated by the earliest message
        assert image.getexif().get_ifd(0x8769)[0x9003] == "2018:08:17 20:21:08"

    metrics = project.metrics
    assert metrics["by_status"]["verified"] == 4 and metrics["remaining"] == 0
    assert metrics["http"]["anonymous"]["requests"] == 4 and metrics["exit_code"] == 0
    assert (project.root / "state" / "runs" / f"{metrics['run_id']}.json").exists()


def test_everything_is_idempotent(project, media):
    project.run("index")
    project.run("fetch")
    before = {f: (project.store / f).stat().st_mtime_ns for f in project.files()}
    calls = len(media.calls)
    for command in (["index"], ["fetch"], ["metadata"], ["organize"], ["verify"]):
        assert project.run(*command) == 0
    assert len(media.calls) == calls
    assert {f: (project.store / f).stat().st_mtime_ns for f in project.files()} == before


def test_no_secrets_in_any_output(project, media, web, capsys):
    (project.root / "cookies.txt").write_text(
        "# Netscape HTTP Cookie File\n.vk.ru\tTRUE\t/\tTRUE\t0\tremixsid\tCOOKIEVALUE\n"
    )
    web.add(CHECK_URL, "<html>COOKIEVALUE</html>")
    web.add("https://vk.com/photo2002_31", status=404)
    web.add("https://vk.com/doc2002_32?hash=SIGNH", status=500)
    project.run("index")
    project.run("-v", "fetch", "--session", "--kinds", "photo,doc,voice")
    captured = capsys.readouterr()
    text = captured.out + captured.err + json.dumps(project.metrics)
    for path in (project.root / "state").rglob("*.json*"):
        text += path.read_text()
    assert "item" in text and "userapi" not in text.replace("userapi.com/[redacted]", "")
    for secret in ("SIGN", "COOKIEVALUE", "sign=", "hash=", "?"):
        assert secret not in text


def test_breaker_pauses_and_the_next_run_resumes(project, web, capsys):
    web.add(B, status=500)
    web.add(VOICE, status=500)
    web.add(A, jpeg("red"))
    web.add(C, jpeg("red"))
    project.run("index")
    assert project.run("fetch") == 2
    assert "progress is saved" in capsys.readouterr().err
    assert project.metrics["status"].startswith("paused") and web.calls == [B] * 4
    web.routes[B] = [(200, jpeg("blue"), {})]
    web.routes[VOICE] = [(200, b"OggS" + b"\0" * 60, {})]
    assert project.run("fetch") == 0
    assert web.calls[-1] == B  # the known-bad item goes last
    assert project.statuses()["verified"] == 4


def test_limits(project, media):
    project.run("index")
    assert project.run("fetch", "--limit", "1") == 0
    assert len(media.calls) == 1 and project.metrics["remaining"] == 3
    assert project.run("fetch", "--kinds", "voice") == 0
    assert media.calls[-1] == VOICE and len(media.calls) == 2


def test_interrupt_uploads_what_is_there(project, media, monkeypatch):
    project.run("index")
    original = media.send

    def send(request, **kwargs):
        if len(media.calls) == 1:
            raise KeyboardInterrupt
        return original(request, **kwargs)

    monkeypatch.setattr(media, "send", send)
    assert project.run("fetch") == 2
    assert project.statuses()["spooled"] == 1  # a hard stop leaves it in the spool
    monkeypatch.setattr(media, "send", original)
    assert project.run("fetch") == 0
    assert project.statuses()["verified"] == 4
    assert media.calls.count(B) == 1  # not downloaded twice


def test_failed_upload_keeps_the_spool(project, media, monkeypatch, capsys):
    from vkbackup.errors import StorageError
    from vkbackup.storage import LocalBackend

    def fail(*_args):
        raise StorageError("disk on fire")

    project.run("index")
    with monkeypatch.context() as patch:
        patch.setattr(LocalBackend, "_write", fail)
        assert project.run("fetch") == 1
    assert "stay in the spool" in capsys.readouterr().err
    assert project.statuses()["spooled"] == 4
    calls = len(media.calls)
    assert project.run("fetch") == 0
    assert project.statuses()["verified"] == 4 and len(media.calls) == calls


def test_changing_the_template_moves_copies(project, media):
    project.run("index")
    project.run("fetch")
    project.configure(template="{year}/{chat_kind}/{date}_{msg_id}.{ext}")
    before = project.files("enriched")
    assert project.run("organize", "--dry-run") == 0
    assert project.files("enriched") == before
    assert project.run("organize") == 0
    assert project.files("enriched") == [
        "2018/dm/2018-08-17_1.jpg", "2019/dm/2019-01-01_2.jpg", "2021/group/2021-04-04_5.jpg",
    ]  # fmt: skip
    assert project.run("organize") == 0 and project.metrics["actions"] == 0
    assert project.run("metadata") == 0 and project.metrics["derived"] == {}


def test_metadata_recreates_deleted_copies(project, media):
    project.run("index")
    project.run("fetch")
    before = project.files("enriched")
    (project.store / "enriched" / before[0]).unlink()
    assert project.run("organize") == 0
    assert project.run("metadata") == 0
    assert project.files("enriched") == before


def test_foreign_files_are_left_alone(project, media):
    project.configure(template="{chat_kind}.{ext}")
    foreign = project.store / "enriched" / "group.jpg"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("mine")
    project.run("index")
    project.run("fetch")
    project.run("organize")
    project.run("metadata")
    assert foreign.read_text() == "mine"
    assert len(project.files("enriched")) == 4  # two in "dm", one with a hash suffix, one foreign


def test_verify_finds_and_requeues_damage(project, media):
    project.run("index")
    project.run("fetch")
    objects = [f for f in project.files() if f.startswith("objects") and f.endswith(".jpg")]
    (project.store / objects[0]).write_bytes(b"damaged")
    (project.store / objects[1]).unlink()
    assert project.run("verify", "--requeue") == 1
    assert project.metrics["verify"] == {"ok": 1, "damaged": 1, "missing": 1}
    assert project.run("fetch") == 0
    assert project.run("verify") == 0


def test_rclone_backend_and_switching(project, media, fake_rclone):
    options = f'remote = "fake:vk"\nbinary = "{fake_rclone.binary}"'
    project.configure(backend="rclone", options=options)
    project.run("index")
    assert project.run("fetch") == 0
    project.store = fake_rclone.root / "vk"
    assert len(project.files("objects")) == 6 and len(project.files("enriched")) == 3
    assert project.run("verify") == 0
    # Move the backup elsewhere, change the config, let `verify` adopt it.
    project.store.rename(project.root / "backup")
    project.configure()
    assert project.run("verify") == 0
    assert project.metrics["verify"] == {"ok": 3}


def moved_backup(project, storage_id=""):
    """The same files under another path, as in a container. The catalog knows the old one."""
    project.store.rename(project.root / "mounted")
    project.store = project.root / "mounted"
    project.configure(options='path = "mounted"')
    if storage_id:
        path = project.root / "vkbackup.toml"
        path.write_text(path.read_text().replace("[storage]", f'[storage]\nid = "{storage_id}"'))


def test_a_storage_id_keeps_a_moved_backup(project, media):
    project.run("index")
    project.run("fetch")
    before, calls = project.files(), len(media.calls)
    recorded = project.sql("SELECT * FROM stored ORDER BY sha256")
    moved_backup(project, storage_id=recorded[0][1])
    for command in ("fetch", "metadata", "organize", "verify"):
        assert project.run(command) == 0
    assert project.metrics["verify"] == {"ok": 3}
    assert project.files() == before and len(media.calls) == calls
    assert project.sql("SELECT * FROM stored ORDER BY sha256") == recorded


@pytest.mark.parametrize("command", ["fetch", "metadata", "organize"])
def test_an_unknown_storage_stops_before_it_writes(project, media, capsys, command):
    project.run("index")
    project.run("fetch")
    before, calls = project.files(), len(media.calls)
    recorded = project.sql("SELECT * FROM stored ORDER BY sha256")
    moved_backup(project)
    capsys.readouterr()
    assert project.run(command) == 3
    message = capsys.readouterr().err
    assert "storage.id" in message and "vkbackup status" in message and "verify" in message
    assert project.files() == before and len(media.calls) == calls
    assert project.sql("SELECT * FROM stored ORDER BY sha256") == recorded


def test_an_adopted_storage_that_lost_everything_is_filled_again(project, media):
    project.run("index")
    project.run("fetch")
    shutil.copytree(project.store, project.root / "copy")
    project.store = project.root / "copy"
    project.configure(options='path = "copy"')
    assert project.run("verify") == 0  # adopts the copy
    shutil.rmtree(project.store)
    assert project.run("verify", "--requeue") == 1
    assert project.run("verify", "--requeue") == 1  # still allowed
    assert project.run("fetch") == 0
    assert len([f for f in project.files("objects") if f.endswith(".jpg")]) == 2
    assert project.run("verify") == 0 and project.metrics["verify"] == {"ok": 3}


def test_a_catalog_without_stored_files_accepts_a_new_storage(project, media):
    project.run("index")
    project.run("fetch")
    shutil.rmtree(project.store)
    assert project.run("verify", "--requeue") == 1  # nothing is stored anywhere now
    project.store = project.root / "new-disk"
    project.configure(options='path = "new-disk"')
    assert project.run("fetch") == 0
    assert project.run("verify") == 0 and project.metrics["verify"] == {"ok": 3}


def test_status_shows_no_password_of_a_remote(project, media, capsys):
    project.run("index")
    project.run("fetch")
    catalog = Catalog(project.root / "state" / "catalog.sqlite")
    for table in ("stored", "enriched"):
        catalog.db.execute(f"UPDATE {table} SET backend = 'rclone:nc,pass=HUNTER2:vk/'")
    catalog.commit()
    catalog.close()
    capsys.readouterr()
    assert project.run("status") == 0
    out = capsys.readouterr().out
    assert "rclone:nc,[options hidden]:vk/" in out and "HUNTER2" not in out


def test_everything_new_is_recorded_under_the_id(project, media, capsys):
    path = project.root / "vkbackup.toml"
    path.write_text(path.read_text().replace("[storage]", '[storage]\nid = "mine"'))
    project.run("index")
    project.run("fetch", "--kinds", "voice")
    assert project.run("fetch") == 0
    for table in ("stored", "sidecars", "enriched"):
        assert project.sql(f"SELECT DISTINCT backend FROM {table}") == [("mine",)], table
    project.configure(template="{year}/{sha256}.{ext}")
    path.write_text(path.read_text().replace("[storage]", '[storage]\nid = "mine"'))
    assert project.run("organize") == 0
    assert project.sql("SELECT DISTINCT backend FROM enriched") == [("mine",)]
    capsys.readouterr()
    project.run("status")
    out = capsys.readouterr().out
    assert "different backend" not in out and re.search(r"mine +3 +3 +\(configured\)", out)
    project.run("doctor")
    assert "(id 'mine')" in capsys.readouterr().out


def test_a_separate_backend_for_copies_has_its_own_id(project, media, capsys):
    path = project.root / "vkbackup.toml"

    def configure(folder: str, extra: str = "") -> None:
        project.configure(template="{year}/{date}_{msg_id}.{ext}")
        separate = f'[enriched]\nbackend = "local"\n{extra}\noptions = {{ path = "{folder}" }}'
        path.write_text(path.read_text().replace("[enriched]", separate))

    configure("copies")
    project.run("index")
    assert project.run("fetch") == 0
    (name,) = project.sql("SELECT DISTINCT backend FROM enriched")[0]
    copies = project.root / "copies"
    before = {p: p.stat().st_mtime_ns for p in copies.rglob("*.jpg")}
    assert len(before) == 3
    copies.rename(project.root / "moved")
    configure("moved", f'id = "{name}"')
    capsys.readouterr()
    assert project.run("metadata") == 0
    assert project.metrics["derived"] == {} and "enriched.id" not in capsys.readouterr().err
    configure("moved")
    project.run("metadata")
    assert "enriched.id" in capsys.readouterr().err


def test_requeue_does_not_forget_a_backup_it_cannot_see(project, media):
    project.run("index")
    project.run("fetch")
    project.configure(options='path = "elsewhere"')
    assert project.run("verify", "--requeue") == 3
    assert project.statuses()["verified"] == 4


def test_verify_adopts_a_moved_backup_for_the_other_commands(project, media):
    project.run("index")
    project.run("fetch")
    moved_backup(project)
    assert project.run("verify") == 0
    assert project.run("fetch") == 0 and project.run("metadata") == 0


def test_report_and_status(project, media, tmp_path, capsys):
    project.run("index")
    project.run("fetch")
    capsys.readouterr()
    assert project.run("status") == 0
    out = capsys.readouterr().out
    assert "unique files stored: 3" in out and "auth_required" in out
    assert project.run("report") == 0
    assert "Alice Example" in capsys.readouterr().out
    assert project.run("report", "--format", "json") == 0
    chats = {c["chat_id"]: c for c in json.loads(capsys.readouterr().out)}
    assert chats[fx.ALICE]["statuses"]["verified"] == 3 and chats[fx.TEAM]["files"] == 1
    target = tmp_path / "r.csv"
    assert project.run("report", "--format", "csv", "-o", str(target)) == 0
    rows = list(csv.DictReader(target.open()))
    assert {r["title"] for r in rows} == {"Alice Example", "Team: A/B"}


def test_session_must_be_logged_in(project, web, capsys):
    (project.root / "cookies.txt").write_text(
        "# Netscape HTTP Cookie File\n.vk.ru\tTRUE\t/\tTRUE\t0\tremixsid\tCOOKIEVALUE\n"
    )
    web.add(CHECK_URL, status=302, Location="https://login.vk.ru/")
    project.run("index")
    assert project.run("fetch", "--session") == 2
    assert "public IP" in capsys.readouterr().err
    assert project.run("doctor") == 1


def test_doctor(project, web, capsys):
    assert project.run("doctor", "--offline") == 0
    assert project.run("doctor", "--infer-tz") == 0
    assert "UTC+03:00" in capsys.readouterr().out
    assert project.run("doctor") == 1  # cookies.txt does not exist
    assert "cookies file not found" in capsys.readouterr().out


def test_init_and_usage_errors(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init"]) == 0
    assert cli.main(["init"]) == 3
    assert cli.main(["status"]) == 1
    assert "vkbackup index" in capsys.readouterr().err
    assert cli.main(["-c", "none.toml", "status"]) == 3
    for argv in (["nonsense"], ["fetch", "--kinds", "cats"], ["fetch", "--limit", "0"]):
        with pytest.raises(SystemExit) as error:
            cli.main(argv)
        assert error.value.code == 3


def test_only_one_command_at_a_time(project, capsys):
    pytest.importorskip("fcntl")
    assert project.run("index") == 0
    with cli._lock(project.root / "state"):
        assert project.run("index") == 1
    assert "another vkbackup command" in capsys.readouterr().err
