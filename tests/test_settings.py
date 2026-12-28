"""`vkbackup config`: every setting with its value and where it comes from."""

from __future__ import annotations

import dataclasses
import json
import tomllib
from pathlib import Path

import pytest

from vkbackup.cli import main
from vkbackup.config import Config
from vkbackup.settings import read_settings


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "vkbackup.toml"
    path.write_text(text, "utf-8")
    return path


def settings(tmp_path: Path, text: str, env: dict[str, str] | None = None):
    return {s.key: s for s in read_settings(write(tmp_path, text), env or {})}


@pytest.fixture(autouse=True)
def _no_variables(monkeypatch):
    import os

    for name in list(os.environ):
        if name.startswith("VKBACKUP_"):
            monkeypatch.delenv(name)


def test_names_the_source_of_every_value(tmp_path):
    found = settings(
        tmp_path,
        '[export]\ntimezone = "UTC"\n[fetch]\nmax_attempts = 4\n[viewer]\nport = 9000\n',
        {"VKBACKUP_VIEWER_PORT": "9001", "VKBACKUP_ENRICHED": "", "VKBACKUP_COOKIES": "/c.txt"},
    )
    assert (found["export.timezone"].value, found["export.timezone"].source) == ("UTC", "file")
    assert found["fetch.max_attempts"].source == "file"  # although it equals the default
    port = found["viewer.port"]
    assert (port.value, port.source, port.variable) == (9001, "environment", "VKBACKUP_VIEWER_PORT")
    assert found["enriched.enabled"].source == "default"  # an empty variable counts as not set
    assert found["fetch.session.cookies_file"].variable == "VKBACKUP_COOKIES"
    assert found["fetch.interval_s"].variable is None


def test_lists_every_key(tmp_path):
    def keys(cls, prefix=""):
        for f in dataclasses.fields(cls):
            if f.name == "base_dir" or f.name == "options":
                continue
            value = getattr(cls, f.name)
            if dataclasses.is_dataclass(value):
                yield from keys(value, f"{prefix}{f.name}.")
            else:
                yield prefix + f.name

    assert set(settings(tmp_path, "")) == set(keys(Config()))


def test_a_table_as_an_option_comes_from_the_file(tmp_path):
    text = '[enriched]\nbackend = "my-plugin"\noptions = { a = { b = 1 } }\n'
    option = settings(tmp_path, text)["enriched.options.a"]
    assert option.source == "file" and option.hidden


def test_storage_options_and_the_variables_for_them(tmp_path):
    text = '[storage]\nid = "old"\n[storage.options]\npath = "backup"\n'
    found = settings(tmp_path, text)
    assert found["storage.options.path"].source == "file"
    found = settings(tmp_path, text, {"VKBACKUP_STORAGE_PATH": "/b"})
    assert found["storage.options.path"].variable == "VKBACKUP_STORAGE_PATH"
    env = {"VKBACKUP_STORAGE_BACKEND": "rclone", "VKBACKUP_RCLONE_REMOTE": "nc:VK",
           "VKBACKUP_RCLONE_CONFIG": "/r.conf"}  # fmt: skip
    found = settings(tmp_path, text, env)
    assert "storage.options.path" not in found  # it belongs to the other backend
    assert (found["storage.id"].value, found["storage.id"].source) == ("", "default")
    assert found["storage.options.remote"].variable == "VKBACKUP_RCLONE_REMOTE"
    assert found["storage.options.config"].variable == "VKBACKUP_RCLONE_CONFIG"


SECRETS = [
    '[storage]\nbackend = "rclone"\noptions = { remote = "nc,pass=hunter2:VK" }\n',
    '[storage]\nbackend = "rclone"\noptions = { remote = ":webdav,pass=hunter2:VK" }\n',
    '[storage]\nbackend = "rclone"\noptions = { remote = "x:", extra_args = ["--p=hunter2"] }\n',
    '[storage]\nbackend = "my-plugin"\noptions = { token = "hunter2" }\n',
    '[storage]\nbackend = "my-plugin"\noptions = { path = "hunter2" }\n',
    '[storage]\nid = "rclone:nc,pass=hunter2:VK/"\n',
    '[enriched]\nbackend = "rclone"\nid = "rclone:nc,pass=hunter2:/"\n',
    '[enriched]\nbackend = "my-plugin"\noptions = { a = { b = "hunter2" } }\n',
    # An option that is harmless for one backend can be a secret of another one
    '[storage]\nbackend = "my-plugin"\noptions = { remote = "hunter2" }\n',
    '[enriched]\nbackend = "my-plugin"\noptions = { path = "hunter2" }\n',
    # Options of a remote whose names do not sound like a secret
    '[storage]\nbackend = "rclone"\noptions = { remote = "nc,bearer=hunter2:VK" }\n',
    '[storage]\nid = "rclone:nc,bearer=hunter2:VK/"\n',
    # Values in the wrong place, and logins in addresses
    '[storage]\nbackend = "rclone"\noptions = { remote = "x:", binary = "rclone --p hunter2" }\n',
    '[enriched]\nbackend = "rclone"\noptions = { remote = "x:", binary = "rclone --p hunter2" }\n',
    '[storage]\nid = "s3://key:hunter2@host/b"\n',
    '[storage]\nbackend = "rclone"\noptions = { remote = "https://u:hunter2@host/x" }\n',
    '[storage]\nbackend = "nc,pass=hunter2:VK"\n',
    '[storage]\nlayout = "pass=hunter2/{sha256}.{ext}"\n',
    '[export]\npath = "https://host/hunter2/Archive.zip"\n',
    '[fetch]\nuser_agent = "x token=hunter2"\n',
    # Mistakes that only the backend itself would notice
    '[storage]\nbackend = "rclone"\noptions = { remote = ["hunter2"] }\n',
    '[storage]\noptions = { path = { pass = "hunter2" } }\n',
]


@pytest.mark.parametrize("text", SECRETS)
@pytest.mark.parametrize("form", ["text", "json"])
def test_never_shows_what_may_be_a_secret(tmp_path, capsys, text, form):
    assert main(["-c", str(write(tmp_path, text)), "config", "--format", form]) == 0
    out = capsys.readouterr().out
    assert "hunter2" not in out
    assert "hidden" in out


def test_the_text_is_valid_toml_with_the_same_values(tmp_path, capsys):
    text = (
        '[export]\nowner_name = "Ольга \\"O\\"\\n#1"\n[scope]\ninclude_chats = ["Fam*", 7]\n'
        "date_from = 2020-01-02\n[fetch]\ninterval_s = 1e6\n"
    )
    path = write(tmp_path, text)
    assert main(["-c", str(path), "config"]) == 0
    out = capsys.readouterr().out
    data = tomllib.loads(out)
    assert data["export"]["owner_name"] == 'Ольга "O"\n#1'
    assert data["scope"]["include_chats"] == ["Fam*", 7]
    assert data["scope"]["date_from"].isoformat() == "2020-01-02"
    assert data["fetch"]["interval_s"] == 1e6
    assert data["state"]["dir"] == str(tmp_path / "state")
    assert "path" not in data["export"]  # not set
    assert str(path) in out


def test_only_what_was_changed(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("VKBACKUP_VIEWER_PORT", "9001")
    path = write(tmp_path, '[export]\ntimezone = "UTC"\n')
    assert main(["-c", str(path), "config", "--changed"]) == 0
    lines = [x for x in capsys.readouterr().out.splitlines() if x and not x.startswith("#")]
    assert [x.split(" = ")[0] for x in lines] == ["export.timezone", "viewer.port"]
    assert lines[0].endswith("# file") and lines[1].endswith("# VKBACKUP_VIEWER_PORT")


def test_json(tmp_path, capsys):
    path = write(tmp_path, "[scope]\ndate_from = 2020-01-02\n")
    assert main(["-c", str(path), "config", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["file"] == str(path)
    by_key = {s["key"]: s for s in data["settings"]}
    assert by_key["scope.date_from"] == {
        "key": "scope.date_from", "value": "2020-01-02", "source": "file",
        "variable": None, "hidden": False,
    }  # fmt: skip
    assert by_key["export.path"]["value"] is None


def test_shows_harmless_values(tmp_path):
    text = """
        [export]
        path = "/a/Archive, new.zip"
        [storage]
        backend = "rclone"
        id = "local:/srv/backup"
        [storage.options]
        remote = "nc:Backups/VK"
        config = "/r.conf"
        binary = "/opt/rclone"
        transfers = 2
        verify_server_copy = "size"
        extra_args = ["--bwlimit"]
    """
    found = settings(tmp_path, text)
    assert [s.key for s in found.values() if s.hidden] == ["storage.options.extra_args"]
    assert found["storage.options.remote"].value == "nc:Backups/VK"
    assert not found["fetch.user_agent"].hidden  # the default has an address in it


def test_odd_characters_keep_the_output_valid(tmp_path, capsys):
    path = write(
        tmp_path,
        '[export]\nowner_name = "a\\u007fb"\n[fetch]\ninterval_s = inf\n[storage]\nbackend = "x"\n'
        '[storage.options]\n"a\\nviewer.port = 1 #\\u001b" = 1\n',
    )
    assert main(["-c", str(path), "config"]) == 0
    out = capsys.readouterr().out
    data = tomllib.loads(out)
    assert data["export"]["owner_name"] == "a\x7fb"
    assert data["viewer"]["port"] == 8080
    assert "\x1b" not in out and "\x7f" not in out

    def strict(name):
        raise AssertionError(name)

    assert main(["-c", str(path), "config", "--format", "json"]) == 0
    items = json.loads(capsys.readouterr().out, parse_constant=strict)["settings"]
    assert {s["key"]: s["value"] for s in items}["fetch.interval_s"] == "inf"


@pytest.mark.parametrize("encoding", ["ascii", "latin-1"])
@pytest.mark.parametrize("form", ["text", "json"])
def test_a_terminal_without_these_letters(tmp_path, monkeypatch, encoding, form):
    import io
    import sys

    path = write(tmp_path, '[export]\nowner_name = "Ольга é 😀"\n')
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding=encoding))
    assert main(["-c", str(path), "config", "--format", form]) == 0
    sys.stdout.flush()
    out = raw.getvalue().decode(encoding)
    if form == "text":
        name = tomllib.loads(out)["export"]["owner_name"]
    else:
        name = {s["key"]: s["value"] for s in json.loads(out)["settings"]}["export.owner_name"]
    assert name == "Ольга é 😀"


def test_an_empty_path_names_its_source(tmp_path, capsys):
    path = write(tmp_path, '[fetch.session]\ncookies_file = ""\n')
    assert main(["-c", str(path), "config", "--changed"]) == 0
    assert "# fetch.session.cookies_file: not set  # file" in capsys.readouterr().out


def test_changes_nothing_and_reports_mistakes(tmp_path, capsys):
    path = write(tmp_path, "")
    assert main(["-c", str(path), "config"]) == 0
    assert [p.name for p in tmp_path.iterdir()] == ["vkbackup.toml"]  # no state folder
    write(tmp_path, "[fetch]\njiter_s = 1\n")
    assert main(["-c", str(path), "config"]) == 3
    assert "did you mean 'jitter_s'" in capsys.readouterr().err
