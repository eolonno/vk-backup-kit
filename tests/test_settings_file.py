"""Changing vkbackup.toml from a program: checked, with all comments, and never half."""

from __future__ import annotations

import errno
import os
import threading
import tomllib

import pytest

from vkbackup import settings_file
from vkbackup.config import config_template
from vkbackup.errors import ConfigError, RefusedError
from vkbackup.settings_file import read, save, with_schedule

WEEKLY = {"every": "week", "on": 1, "time": "03:00"}
DAILY = {"every": "day", "time": "04:00"}


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "vkbackup.toml"
    path.write_bytes(b'# mine\n[export]\ntimezone = "UTC"  # here\n')
    path.chmod(0o640)
    return path


def test_saves_and_keeps_the_version_before(path):
    old, version = read(path)
    new = old.replace('"UTC"', '"Europe/Berlin"')
    after = save(path, new, version, env={})
    assert read(path) == (new, after) and after != version
    assert path.with_name("vkbackup.toml.previous").read_text("utf-8") == old
    assert path.stat().st_mode & 0o777 == 0o640
    assert len(list(path.parent.iterdir())) == 2


def test_does_not_replace_what_somebody_else_wrote(path):
    text, version = read(path)
    path.write_text("# from an editor\n", "utf-8")
    with pytest.raises(RefusedError, match="changed"):
        save(path, text, version, env={})
    assert path.read_text("utf-8") == "# from an editor\n"
    assert len(list(path.parent.iterdir())) == 1


@pytest.mark.parametrize(
    ("text", "message"),
    [("[export]\ntimezone = \n[fetch]\n", "line 2"), ("[fetch]\njiter_s = 1\n", "jitter_s")],
)
def test_a_wrong_file_is_not_saved(path, text, message):
    before = read(path)
    with pytest.raises(ConfigError, match=message):
        save(path, text, before[1], env={})
    assert read(path) == before and len(list(path.parent.iterdir())) == 1


def test_a_failure_leaves_the_file_as_it_was(path, monkeypatch):
    before = read(path)

    def fail(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        save(path, "", before[1], env={})
    assert read(path) == before and len(list(path.parent.iterdir())) == 1


def test_a_save_of_an_editor_in_the_last_moment_is_kept(path, monkeypatch):
    version, write = read(path)[1], settings_file.write_atomic

    def slow(target, *args, **more):
        write(target, *args, **more)
        if target.name.endswith(".previous"):
            path.write_text("# from an editor\n", "utf-8")

    monkeypatch.setattr(settings_file, "write_atomic", slow)
    with pytest.raises(RefusedError, match="changed"):
        save(path, "", version, env={})
    assert path.read_text("utf-8") == "# from an editor\n"


def test_the_file_of_the_image_counts_as_read_only(path, tmp_path, monkeypatch):
    copy = tmp_path / "copy.toml"
    copy.write_bytes(path.read_bytes())
    monkeypatch.setattr(settings_file, "_IMAGE_FILE", path)
    monkeypatch.setattr(settings_file, "_IMAGE_COPY", copy)
    with pytest.raises(OSError) as caught:
        save(path, "", read(path)[1], env={})
    assert caught.value.errno == errno.EROFS and path.read_bytes() == copy.read_bytes()
    copy.write_text("# another one\n", "utf-8")  # so this file is mounted there by the user
    save(path, "", read(path)[1], env={})
    assert path.read_bytes() == b""


def test_the_version_before_can_stay_as_it_is(path):
    first = read(path)[0]
    version = save(path, "# 2\n", read(path)[1], env={})
    save(path, "# 3\n", version, env={}, keep=False)
    assert path.with_name("vkbackup.toml.previous").read_text("utf-8") == first


def test_the_owner_stays_the_same(path, monkeypatch):
    seen = []
    monkeypatch.setattr(os, "chown", lambda _path, uid, gid: seen.append((uid, gid)))
    save(path, "", read(path)[1], env={})
    owner = path.stat()
    assert seen == [(owner.st_uid, owner.st_gid)] * 2


def test_the_line_ends_stay_the_same():
    out = with_schedule('[export]\r\ntimezone = "UTC"\r\n', {"retry": WEEKLY})
    assert out.count("\n") == out.count("\r\n") > 5
    assert "\r" not in with_schedule('[export]\ntimezone = "UTC"\n', {"retry": WEEKLY})


def test_a_link_stays_a_link(path, tmp_path):
    link = tmp_path / "link.toml"
    link.symlink_to(path)
    save(link, "", read(link)[1], env={})
    assert link.is_symlink() and path.read_bytes() == b""


def test_of_two_at_the_same_time_only_one_wins(path):
    version, results = read(path)[1], []
    barrier = threading.Barrier(8)

    def run(n):
        barrier.wait()
        try:
            save(path, f"# {n}\n", version, env={})
            results.append(n)
        except RefusedError:
            pass

    threads = [threading.Thread(target=run, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 1 and read(path)[0] == f"# {results[0]}\n"


TEXTS = [
    "",
    "[a]\nb = 1",
    config_template(),
    config_template(container=True),
    config_template().replace("\n", "\r\n"),
    'viewer.port = 1  # c\nexport = { timezone = "UTC" }\n',
    'schedule = { verify = { every = "day", time = "01:00" } }\n',
    'schedule.verify.every = "day"\nschedule.verify.time = "01:00"\n',
    '[schedule.verify]\nevery = "month"  # why\non = 3\ntime = "01:00"\n\n[viewer]\nport = 1\n',
    '[schedule.verify]\nevery = "day"\ntime = "01:00"\n[viewer]\n[schedule.retry]\nevery = "day"\n'
    'time = "02:00"\n',
]


@pytest.mark.parametrize("text", TEXTS)
@pytest.mark.parametrize("rules", [{}, {"retry": WEEKLY}, {"retry": DAILY, "verify": WEEKLY}])
def test_the_schedule_changes_and_nothing_else(text, rules):
    out = with_schedule(text, rules)
    others = {k: v for k, v in tomllib.loads(text).items() if k != "schedule"}
    data = tomllib.loads(out)
    assert data.pop("schedule", {}) == rules and data == others
    assert with_schedule(out, rules) == out
    for line in text.splitlines():
        if line.startswith("#"):
            assert line in out.splitlines()


def test_a_comment_on_a_rule_stays():
    assert "# why" in with_schedule(TEXTS[8], {"verify": WEEKLY})


def test_an_edit_that_would_change_more_is_refused(monkeypatch):
    monkeypatch.setattr(settings_file.tomlkit, "dumps", lambda _doc: "other = 1\n")
    with pytest.raises(ConfigError, match="by hand"):
        with_schedule("", {"retry": WEEKLY})
