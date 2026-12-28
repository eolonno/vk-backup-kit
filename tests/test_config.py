from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from vkbackup.config import build_config, config_template, load_config, parse_timezone
from vkbackup.errors import ConfigError
from vkbackup.storage import create_backends

EXAMPLES = Path(__file__).parents[1] / "examples"


def build(tmp_path: Path, env: dict[str, str] | None = None, **tables: object):
    return build_config(dict(tables), tmp_path, env=env or {})


def test_defaults_and_relative_paths(tmp_path):
    cfg = build(tmp_path, export={"path": "Archive.zip"})
    assert cfg.export_path == tmp_path / "Archive.zip"
    assert cfg.state.dir == tmp_path / "state"
    assert cfg.storage.backend == "local" and not cfg.enriched.enabled


def test_values_are_converted(tmp_path):
    cfg = build(
        tmp_path,
        scope={
            "date_from": "2020-01-02",
            "include_chats": ["Fam*", 7],
            "date_to": date(2021, 1, 1),
        },
        fetch={"interval_s": 2},
    )
    assert cfg.scope.date_from == date(2020, 1, 2)
    assert cfg.scope.include_chats == ("Fam*", 7)
    assert cfg.fetch.interval_s == 2.0


INVALID = [
    ({"fetch": {"jiter_s": 1}}, "fetch.jiter_s: unknown key; did you mean 'jitter_s'?"),
    ({"fetsh": {}}, "fetsh: unknown key; did you mean 'fetch'?"),
    ({"base_dir": "x"}, "base_dir: unknown key"),
    ({"fetch": {"interval_s": "1"}}, "fetch.interval_s: expected a number, got string"),
    ({"fetch": {"interval_s": -1}}, "fetch.interval_s: must not be negative"),
    ({"fetch": {"session": {"jitter_s": -1}}}, "fetch.session.jitter_s: must not be negative"),
    ({"fetch": {"max_attempts": 0}}, "fetch.max_attempts: must be at least 1"),
    ({"fetch": {"max_attempts": True}}, "fetch.max_attempts: expected an integer"),
    ({"scope": {"chat_kinds": ["dm", "chat"]}}, "scope.chat_kinds[1]: 'chat' is not one of"),
    ({"scope": {"include_chats": [1.5]}}, "scope.include_chats[0]: expected integer or string"),
    ({"scope": {"own_uploads_only": 1}}, "scope.own_uploads_only: expected true or false"),
    ({"scope": {"date_from": "soon"}}, "scope.date_from: expected a YYYY-MM-DD date"),
    ({"scope": {"date_from": "2021-01-01", "date_to": "2020-01-01"}}, "scope.date_from: is after"),
    ({"export": {"timezone": "Mars/Base"}}, "export.timezone: unknown timezone 'Mars/Base'"),
    ({"export": []}, "export: expected a table"),
    ({"storage": {"layout": "{sha8}.{ext}"}}, "storage.layout: must contain {sha256}"),
    ({"storage": {"layout": "../{sha256}.{ext}"}}, "storage.layout: must be a relative path"),
    ({"storage": {"id": " x"}}, "storage.id: must not start or end"),
    ({"enriched": {"backend": "local", "id": "x "}}, "enriched.id: must not start or end"),
    ({"enriched": {"enabled": True, "id": "x"}}, "enriched.id: needs"),
    ({"enriched": {"template": "{chat}/{sha256}.{ext}"}}, "enriched.template: unknown variable {chat}"),
    ({"enriched": {"template": "{sha256}"}}, "enriched.template: must end with .{ext}"),
    ({"enriched": {"kinds": ["photos"]}}, "enriched.kinds[0]: 'photos' is not one of"),
    ({"enriched": {"prefix": "../up"}}, "enriched.prefix: must be a plain relative folder"),
    ({"enriched": {"enabled": True, "prefix": ""}}, "enriched.prefix: must not be empty"),
    ({"enriched": {"enabled": True, "prefix": "objects"}}, "enriched.prefix: overlaps"),
    ({"enriched": {"enabled": True, "options": {"path": "x"}}}, "enriched.options: needs"),
    ({"viewer": {"port": 70000}}, "viewer.port: must be between"),
    ({"viewer": {"page_size": 0}}, "viewer.page_size: must be between"),
    ({"viewer": {"timezone": "Mars/Base"}}, "viewer.timezone: unknown timezone"),
    ({"publish": {"remote_path": "../up.sqlite"}}, "publish.remote_path: must be a relative path"),
    ({"publish": {"remote_path": ""}}, "publish.remote_path: must be a relative path"),
    ({"worker": {"poll_s": 0}}, "worker.poll_s: must be at least 1"),
    ({"worker": {"poll_s": 1e12}}, "worker.poll_s: must be at most"),
    ({"worker": {"settle_s": -1}}, "worker.settle_s: must not be negative"),
    ({"worker": {"max_upload_mb": 0}}, "worker.max_upload_mb: must be at least 1"),
    ({"schedule": {"fetch": {}}}, "schedule.fetch: unknown key"),
    ({"schedule": {"retry": {"every": "hour", "time": "03:00"}}}, "schedule.retry: every must be"),
    ({"schedule": {"retry": {"every": "day"}}}, "schedule.retry: time must be"),
    ({"schedule": {"retry": {"every": "week", "time": "03:00"}}}, "schedule.retry: on must be"),
    ({"schedule": {"verify": {"every": "day", "on": 2, "time": "03:00"}}}, "schedule.verify: on"),
    ({"schedule": {"verify": {"every": "month", "on": 29, "time": "03:00"}}}, "schedule.verify"),
    ({"logging": {"level": "LOUD"}}, "logging.level: must be one of"),
    ({"logging": {"console": "pretty"}}, "logging.console: must be"),
    ({"fetch": {"session": {"cookies_file": "c", "browser": "firefox"}}}, "fetch.session: set either"),
]  # fmt: skip


@pytest.mark.parametrize("key", ["basic_auth_user", "basic_auth_password"])
def test_the_removed_login_is_explained(tmp_path, key):
    with pytest.raises(ConfigError, match=f"viewer.{key}: the login was removed") as error:
        build(tmp_path, viewer={key: "hunter2"})
    assert "hunter2" not in str(error.value)


@pytest.mark.parametrize(
    "tables",
    [
        {"viewer": [{"basic_auth_password": "hunter2"}]},
        {"viewer": "hunter2"},
        {"storage": [{"options": {"remote": ":webdav,pass=hunter2:"}}]},
        {"storage": {"options": "hunter2"}},
        {"publish": {"remote_path": ["hunter2"]}},
        {"storage": {"backend": "rclone", "options": {"remote": "x:", "extra_args": "hunter2"}}},
        {"storage": {"backend": "rclone", "options": {"remote": "x:", "binary": ["hunter2"]}}},
        {"storage": {"backend": "rclone", "options": {"remote": ["hunter2"]}}},
    ],
)
def test_errors_do_not_show_what_may_be_a_secret(tmp_path, tables):
    with pytest.raises(ConfigError, match="expected") as error:
        create_backends(build(tmp_path, **tables))
    assert "hunter2" not in str(error.value)


@pytest.mark.parametrize(("tables", "message"), INVALID)
def test_errors_name_the_key(tmp_path, tables, message):
    with pytest.raises(ConfigError) as error:
        build(tmp_path, **tables)
    assert str(error.value).startswith(message)


def test_environment_overrides(tmp_path):
    env = {
        "VKBACKUP_EXPORT": "/data/x.zip",
        "VKBACKUP_COOKIES": "/run/cookies.txt",
        "VKBACKUP_LOG_LEVEL": "debug",
        "VKBACKUP_RCLONE_CONFIG": "/run/rclone.conf",
        "VKBACKUP_STORAGE_ID": "rclone:old:VK/",
    }
    storage = {"backend": "rclone", "options": {"remote": "r:x"}}
    cfg = build(tmp_path, env, export={"path": "Archive.zip"}, storage=storage)
    assert cfg.export_path == Path("/data/x.zip")
    assert cfg.fetch.session.cookies_file == Path("/run/cookies.txt")
    assert cfg.logging.level == "debug"
    assert cfg.storage.options["config"] == "/run/rclone.conf"
    assert cfg.storage.id == "rclone:old:VK/"


@pytest.mark.parametrize(
    ("text", "hours"),
    [("UTC+03:00", 3), ("+3", 3), ("GMT-0530", -5.5), ("UTC", 0), ("Asia/Tokyo", 9)],
)
def test_timezones(text, hours):
    from datetime import datetime

    assert datetime(2020, 1, 1, tzinfo=parse_timezone(text)).utcoffset() == timedelta(hours=hours)


def test_missing_and_broken_files(tmp_path):
    with pytest.raises(ConfigError, match="vkbackup init"):
        load_config(tmp_path / "none.toml")
    (tmp_path / "bad.toml").write_text("[export\n")
    with pytest.raises(ConfigError, match="invalid TOML"):
        load_config(tmp_path / "bad.toml")


def test_template_is_valid_and_documents_the_real_defaults(tmp_path):
    """Uncommenting every line must give a valid config that equals the defaults."""
    import dataclasses
    import re

    path = tmp_path / "vkbackup.toml"
    path.write_text(config_template())
    plain = load_config(path, env={})
    text = re.sub(r"^# (?=\w+ = )", "", config_template(), flags=re.M)
    skip = ("cookies_file", "browser", "remote", "config", "binary", "extra_args", "transfers",
            "verify_server_copy", "json_file", "metrics_file", "include_chats", "date_",
            "every", "on = ", "time = ")  # fmt: skip
    lines = [line for line in text.splitlines() if not line.startswith(skip)]
    path.write_text("\n".join(lines).replace('path = "/mnt/photos/VK"', ""))
    assert dataclasses.asdict(load_config(path, env={})) == dataclasses.asdict(plain)


@pytest.mark.parametrize("path", sorted(EXAMPLES.glob("*.toml")), ids=lambda p: p.stem)
def test_examples_load(path):
    from vkbackup.storage import create_backends

    create_backends(load_config(path, env={}))


def test_reference_documents_every_key():
    import dataclasses

    from vkbackup.config import ENV_KEYS, Config

    text = (EXAMPLES.parent / "docs" / "configuration.md").read_text("utf-8")
    config = Config()
    sections = [getattr(config, f.name) for f in dataclasses.fields(config) if f.name != "base_dir"]
    for section in (*sections, config.fetch.session):
        for f in dataclasses.fields(section):
            assert f"`{f.name}`" in text or f".{f.name}]" in text, f.name
    assert all(name in text for name in ENV_KEYS)


def test_the_env_example_names_real_settings():
    """Uncommented, each line must be a variable that something reads."""
    from vkbackup.config import ENV_KEYS

    root = EXAMPLES.parent
    lines = (root / ".env.example").read_text("utf-8").splitlines()
    names = [m[1] for line in lines if (m := re.match(r"# ([A-Z_]+)=", line))]
    known = "".join(
        (root / f).read_text("utf-8")
        for f in ("compose.yaml", "src/vkbackup/config.py", "web/src/lib/server/config/index.ts")
    )
    assert len(names) > 10
    for name in names:
        assert name in ENV_KEYS or name in known or name.startswith("RCLONE_CONFIG_STORE_"), name


def test_there_are_examples():
    assert len(list(EXAMPLES.glob("*.toml"))) >= 3


def test_viewer_settings_from_the_environment(tmp_path):
    env = {
        "VKBACKUP_STORAGE_BACKEND": "rclone",
        "VKBACKUP_RCLONE_REMOTE": "cloud:VK",
        "VKBACKUP_STORAGE_PATH": "/backup",  # for "local" only
        "VKBACKUP_VIEWER_PORT": "9000",
        "VKBACKUP_VIEWER_CACHE_DIR": "/cache",
        "VKBACKUP_VIEWER_PREFER_ENRICHED": "false",
    }
    cfg = build(tmp_path, env)
    assert cfg.storage.options == {"remote": "cloud:VK"}
    assert cfg.viewer.port == 9000 and cfg.viewer.cache_dir == Path("/cache")
    assert not cfg.viewer.prefer_enriched
    with_file = {"storage": {"options": {"path": "backup"}}}
    env = {"VKBACKUP_STORAGE_BACKEND": "rclone", "VKBACKUP_RCLONE_REMOTE": "cloud:VK"}
    assert build_config(with_file, tmp_path, env).storage.options == {"remote": "cloud:VK"}
    with_id = {"storage": {"id": "mine", "options": {"path": "backup"}}}
    assert build_config(with_id, tmp_path, env).storage.id == ""  # of the other backend
    env = {"VKBACKUP_VIEWER_ALLOWED_HOSTS": "vk.example.org, nas.local"}
    assert build(tmp_path, env).viewer.allowed_hosts == ("vk.example.org", "nas.local")
    for wrong in ("vk.example.org:8443", "https://vk.example.org"):
        with pytest.raises(ConfigError, match="allowed_hosts"):
            build(tmp_path, {"VKBACKUP_VIEWER_ALLOWED_HOSTS": wrong})
    local = build(tmp_path, {"VKBACKUP_STORAGE_PATH": "/backup"})
    assert local.storage.options == {"path": "/backup"}


@pytest.mark.parametrize(
    ("name", "value"),
    [("VKBACKUP_VIEWER_PORT", "http"), ("VKBACKUP_VIEWER_PREFER_ENRICHED", "maybe")],
)
def test_bad_environment_values_name_the_variable(tmp_path, name, value):
    with pytest.raises(ConfigError, match=f"^{name}: must be"):
        build(tmp_path, {name: value})


def test_the_small_viewer_can_use_the_published_copy():
    env = {"VKBACKUP_STATE_DIR": "/published", "VKBACKUP_STORAGE_PATH": "/backup"}
    cfg = load_config(EXAMPLES.parent / "deploy" / "container.toml", env=env)
    assert cfg.publish.path == cfg.state.dir / "catalog.sqlite"


@pytest.mark.parametrize("backend", ["local", "rclone"])
def test_container_config_works_with_both_backends(backend):
    from vkbackup.storage import create_backends

    env = {
        "VKBACKUP_STORAGE_PATH": "/backup",  # set by the image
        "VKBACKUP_STORAGE_BACKEND": backend,
        "VKBACKUP_RCLONE_REMOTE": "store:VK",
    }
    cfg = load_config(EXAMPLES.parent / "deploy" / "container.toml", env=env)
    primary, _ = create_backends(cfg)
    assert primary.identity == {"local": "local:/backup", "rclone": "rclone:store:VK/"}[backend]
    assert cfg.viewer.host == "0.0.0.0" and cfg.state.dir == Path("/data")
