"""Changing vkbackup.toml from a program: checked, with all comments, and never half."""

from __future__ import annotations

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
