"""Every setting with its value and where the value comes from, for `vkbackup config`."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from vkbackup.config import Config, load_with_sources

#: Options that cannot hold a password. Those of plugins are not known, so they are hidden.
_PLAIN_OPTIONS = {
    "local": {"path"},
    "rclone": {"remote", "config", "binary", "transfers", "verify_server_copy"},
}


@dataclass(frozen=True, slots=True)
class Setting:
    key: str
    value: Any  # None if it is not set or hidden
    source: str  # "default", "file" or "environment"
    variable: str | None  # the environment variable that sets it
    hidden: bool


def read_settings(path: Path, env: Mapping[str, str] | None = None) -> list[Setting]:
    cfg, sources = load_with_sources(path, env)
    found = []
    for keys, value in _values(cfg, ()):
        variable = sources.get(keys)
        source = "default" if variable is None else "environment" if variable else "file"
        hidden = _may_be_secret(cfg, keys, value)
        shown = None if hidden else _plain(value)
        found.append(Setting(".".join(keys), shown, source, variable or None, hidden))
    return found


def _values(node: Any, prefix: tuple[str, ...]) -> Iterator[tuple[tuple[str, ...], Any]]:
    for f in dataclasses.fields(node):
        value, keys = getattr(node, f.name), (*prefix, f.name)
        if keys == ("base_dir",):
            continue
        if dataclasses.is_dataclass(value):
            yield from _values(value, keys)
        elif isinstance(value, dict):
            yield from (((*keys, name), option) for name, option in value.items())
        else:
            yield keys, value


def _may_be_secret(cfg: Config, keys: tuple[str, ...], value: Any) -> bool:
    if keys[0] not in ("storage", "enriched"):
        return False
    section = cfg.storage if keys[0] == "storage" else cfg.enriched
    if keys[1] == "options":
        known = keys[2] in _PLAIN_OPTIONS.get(section.backend, ())
        if not known or not isinstance(value, str | int):
            return True
    # A remote such as `nc,pass=...:VK` has its options between commas.
    return keys[-1] in ("id", "remote") and "," in str(value)


def _plain(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    return list(value) if isinstance(value, tuple) else value


def settings_text(path: Path, settings: Sequence[Setting], form: str) -> str:
    if form == "json":
        data = {"file": str(path), "settings": [dataclasses.asdict(s) for s in settings]}
        return json.dumps(data, ensure_ascii=False, indent=2)
    lines = [f"# {json.dumps(str(path), ensure_ascii=False)}"]
    for s in settings:
        source = s.variable or s.source
        if s.hidden:
            lines.append(f"# {s.key}: hidden, it may contain a password  # {source}")
        elif s.value is None:
            lines.append(f"# {s.key}: not set")
        else:
            lines.append(f"{s.key} = {_toml(s)}  # {source}")
    return "\n".join(lines)


def _toml(setting: Setting) -> str:
    if setting.key in ("scope.date_from", "scope.date_to"):
        return str(setting.value)
    if isinstance(setting.value, float):
        return repr(setting.value)
    return json.dumps(setting.value, ensure_ascii=False)
