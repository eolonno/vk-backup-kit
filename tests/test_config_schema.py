"""The JSON Schema for editors must agree with what the program accepts."""

from __future__ import annotations

import dataclasses
import json
import tomllib
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft7Validator

from tests.test_config import EXAMPLES, INVALID
from vkbackup.config import Config, build_config, config_template
from vkbackup.storage import LocalBackend, RcloneBackend
from vkbackup.storage.base import Options

SCHEMA = json.loads(resources.files("vkbackup").joinpath("config.schema.json").read_text("utf-8"))
VALIDATOR = Draft7Validator(SCHEMA, format_checker=Draft7Validator.FORMAT_CHECKER)
#: Rules that a schema cannot express.
ONLY_IN_THE_PROGRAM = ("scope.date_from: is after", "unknown timezone", "enriched.prefix: overlaps")


def as_json(value: Any) -> Any:
    """Editors see TOML dates as strings."""
    if isinstance(value, dict):
        return {k: as_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [as_json(v) for v in value]
    return value.isoformat() if isinstance(value, date) else value


def problems(tables: dict[str, Any]) -> list[str]:
    return [f"{e.json_path}: {e.message}" for e in VALIDATOR.iter_errors(as_json(tables))]


def test_is_a_valid_schema():
    Draft7Validator.check_schema(SCHEMA)


def test_has_every_key_with_its_default():
    def compare(config: Any, schema: dict[str, Any], where: str) -> None:
        fields = {f.name: getattr(config, f.name) for f in dataclasses.fields(config)}
        fields.pop("base_dir", None)
        assert schema["properties"].keys() == fields.keys(), where
        assert schema["additionalProperties"] is False, where
        for name, value in fields.items():
            entry, path = schema["properties"][name], f"{where}.{name}"
            assert entry["description"], path
            if dataclasses.is_dataclass(value):
                compare(value, entry, path)
            elif value in (None, "", {}):
                assert "default" not in entry, path
            else:
                plain = str(value) if isinstance(value, Path) else value
                assert entry["default"] == (list(plain) if isinstance(plain, tuple) else plain), (
                    path
                )

    compare(Config(), SCHEMA, "")


@pytest.mark.parametrize(
    ("backend", "values"),
    [(LocalBackend, {"path": "x"}), (RcloneBackend, {"remote": "r:x", "config": "c"})],
)
def test_has_every_backend_option(tmp_path, backend, values):
    options = Options(values, tmp_path, "storage.options")
    backend.from_options(options)
    known = SCHEMA["definitions"][f"{backend.name}_options"]["properties"]
    assert known.keys() == options._known


@pytest.mark.parametrize(("tables", "message"), INVALID)
def test_rejects_what_the_program_rejects(tables, message):
    assert bool(problems(tables)) != any(rule in message for rule in ONLY_IN_THE_PROGRAM)


@pytest.mark.parametrize(
    "tables",
    [
        {},
        {"scope": {"include_chats": ["Family*", 2000000001], "date_from": date(2020, 1, 31)}},
        {"scope": {"date_from": "2020-01-31"}},
        {"logging": {"level": "debug", "json_file": ""}},
        {"fetch": {"interval_s": 2, "session": {"cookies_file": "c", "browser": ""}}},
        {"storage": {"layout": "{sha256}.{ext}"}},
        {"storage": {"backend": "my-plugin", "options": {"bucket": "x", "parts": 3}}},
        {"storage": {"backend": "rclone", "options": {"remote": "r:x", "transfers": 2}}},
        {"enriched": {"enabled": True, "backend": "local", "options": {"path": "/mnt/x"}}},
        {"enriched": {"enabled": True, "backend": "local", "prefix": "", "options": {"path": "x"}}},
        {"enriched": {"template": "{chat_kind}/{chat_title}/{date}_{msg_id}-{ord}.{ext}"}},
        {"schedule": {"retry": {"every": "day", "time": "03:00"}}},
        {
            "schedule": {
                "retry": {"every": "week", "on": 7, "time": "23:59"},
                "verify": {"every": "month", "on": 28, "time": "00:00"},
            }
        },
        {"viewer": {"port": 0, "allowed_hosts": ["vk.example.org"]}},
    ],
)
def test_accepts_what_the_program_accepts(tmp_path, tables):
    assert problems(tables) == []
    build_config(tables, tmp_path, env={})


@pytest.mark.parametrize(
    "tables",
    [
        {"storage": {"options": {"remote": "r:x"}}},
        {"storage": {"backend": "rclone", "options": {"path": "x"}}},
        {"storage": {"backend": "rclone", "options": {"remote": "no-colon"}}},
        {"storage": {"backend": "rclone", "options": {"verify_server_copy": "never"}}},
        {"enriched": {"backend": "local", "options": {"remote": "r:x"}}},
    ],
)
def test_checks_the_options_of_known_backends(tables):
    assert problems(tables)


FILES = [*sorted(EXAMPLES.glob("*.toml")), EXAMPLES.parent / "deploy" / "container.toml"]


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_accepts_our_own_files(path):
    assert problems(tomllib.loads(path.read_text("utf-8"))) == []


def test_new_configs_point_to_the_schema():
    directive = f"#:schema {SCHEMA['$id']}"
    assert config_template().splitlines()[0] == directive
    assert problems(tomllib.loads(config_template())) == []
    source = Path(__file__).parents[1] / "src" / "vkbackup" / "config.schema.json"
    assert source.is_file() and SCHEMA["$id"].endswith("/main/src/vkbackup/config.schema.json")
    assert directive in (EXAMPLES.parent / "docs" / "configuration.md").read_text("utf-8")
