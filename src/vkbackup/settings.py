"""Every setting with its value and where the value comes from, for `vkbackup config`."""

from __future__ import annotations

import dataclasses
import json
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from vkbackup.config import Config, load_with_sources
from vkbackup.logs import redact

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
    for keys, value in values_of(cfg, ()):
        variable = sources.get(keys)
        source = "default" if variable is None else "environment" if variable else "file"
        hidden = source != "default" and may_be_secret(cfg, keys, value)
        shown = None if hidden else _plain(value)
        found.append(Setting(".".join(keys), shown, source, variable or None, hidden))
    return found


def values_of(node: Any, prefix: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Any]]:
    for f in dataclasses.fields(node):
        value, keys = getattr(node, f.name), (*prefix, f.name)
        if keys == ("base_dir",):
            continue
        if dataclasses.is_dataclass(value):
            yield from values_of(value, keys)
        elif isinstance(value, dict):
            yield from (((*keys, name), option) for name, option in value.items())
        else:
            yield keys, value


def may_be_secret(cfg: Config, keys: tuple[str, ...], value: Any) -> bool:
    text = str(value)
    # Addresses can have a login or a signature. `Path` makes one slash of two.
    if redact(text) != text or re.search(r"\bhttps?:/|://", text):
        return True
    if keys[0] not in ("storage", "enriched"):
        return False
    section = cfg.storage if keys[0] == "storage" else cfg.enriched
    if keys[1] == "options":
        known = keys[2] in _PLAIN_OPTIONS.get(section.backend, ())
        if not known or not isinstance(value, str | int):
            return True
    # A remote such as `nc,pass=...:VK` has its options between commas.
    if keys[-1] in ("id", "remote"):
        return "," in text
    return keys[-1] == "binary" and len(text.split()) > 1  # with arguments, by mistake


def _plain(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)  # JSON has no such numbers
    return list(value) if isinstance(value, tuple) else value


def settings_text(
    path: Path, settings: Sequence[Setting], form: str, encoding: str = "utf-8"
) -> str:
    """Valid TOML or JSON, also if the encoding of the terminal lacks some letters."""
    if form == "json":
        data = {"file": str(path), "settings": [dataclasses.asdict(s) for s in settings]}
        text = json.dumps(data, ensure_ascii=False, indent=2)
        return text if _fits(text, encoding) else json.dumps(data, indent=2)
    lines = [f"# {_string(str(path))}"]
    for s in settings:
        source = s.variable or s.source
        if s.hidden:
            lines.append(f"# {_key(s.key)}: hidden, it may contain a password  # {source}")
        elif s.value is None:
            lines.append(f"# {s.key}: not set" + ("" if source == "default" else f"  # {source}"))
        else:
            lines.append(f"{s.key} = {_toml(s)}  # {source}")
    text = "\n".join(lines)
    if _fits(text, encoding):
        return text
    return re.sub(r"[^\x00-\x7f]", lambda m: f"\\U{ord(m[0]):08x}", text)


def _fits(text: str, encoding: str) -> bool:
    try:
        text.encode(encoding)
    except UnicodeEncodeError:
        return False
    return True


def _string(text: str) -> str:
    """JSON leaves DEL as it is. Bytes of a path that are not UTF-8 cannot be shown in TOML."""
    text = re.sub(r"[\ud800-\udfff]", "\ufffd", text)
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def _key(key: str) -> str:
    """The name of an option is free text, which must not look like another line."""
    return key if re.fullmatch(r"[\w.-]+", key, re.ASCII) else _string(key)


def _toml(setting: Setting) -> str:
    if setting.key in ("scope.date_from", "scope.date_to"):
        return str(setting.value)
    if setting.value in ("inf", "nan", "-inf") and setting.key.endswith("_s"):
        return str(setting.value)
    if isinstance(setting.value, str):
        return _string(setting.value)
    if isinstance(setting.value, list):
        return f"[{', '.join(_string(v) if isinstance(v, str) else str(v) for v in setting.value)}]"
    return json.dumps(setting.value)
