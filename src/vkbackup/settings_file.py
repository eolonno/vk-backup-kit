"""Changes `vkbackup.toml` for a program, so that people can still edit it by hand.

Comments stay, a wrong file is never saved, and what somebody else wrote is not replaced.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import threading
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError

from vkbackup.config import build_config
from vkbackup.errors import ConfigError, RefusedError

_saving = threading.Lock()


def _version(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(path: Path) -> tuple[str, str]:
    """The text and its version, which `save` wants back."""
    data = path.read_bytes()
    try:
        return data.decode("utf-8"), _version(data)
    except UnicodeDecodeError:
        raise ConfigError(f"{path}: not UTF-8") from None


def save(path: Path, text: str, version: str, env: Mapping[str, str] | None = None) -> str:
    """Returns the new version. RefusedError if the file is not the one with `version` any more."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"not valid TOML: {exc}") from None
    build_config(data, path.absolute().parent, env)
    new = text.encode("utf-8")
    with _saving:
        old = path.read_bytes()
        if _version(old) != version:
            raise RefusedError("changed")
        if new != old:
            target = path.resolve()
            write_atomic(target.with_name(f"{target.name}.previous"), old, like=target)
            write_atomic(target, new, like=target)
    return _version(new)


def write_atomic(path: Path, data: bytes, like: Path | None = None) -> None:
    """All or nothing. Only for the owner, or with the mode of `like`."""
    handle, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".part", dir=path.parent)
    part = Path(name)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if like:
            shutil.copymode(like, part)
        os.replace(part, path)  # noqa: PTH105
    finally:
        part.unlink(missing_ok=True)


def with_schedule(text: str, rules: Mapping[str, Mapping[str, Any]]) -> str:
    """The same file with these rules in `[schedule]`, and no others."""
    wanted = tomllib.loads(text)
    before = wanted.pop("schedule", {})
    if before == rules:
        return text
    if rules:
        wanted["schedule"] = {action: dict(rule) for action, rule in rules.items()}
    # In place, which keeps comments on the rules. Not every way to write a table allows that.
    for afresh in (False, True):
        try:
            doc = tomlkit.parse(text)
            if "schedule" in doc and (afresh or not rules):
                del doc["schedule"]
            if rules:
                _put(doc, rules)
            out = tomlkit.dumps(doc)
            if tomllib.loads(out) == wanted:
                return out
        except (TOMLKitError, ValueError, KeyError, TypeError, AttributeError):
            continue
    raise ConfigError("schedule: cannot be changed in this file; edit it by hand")


def _put(doc: Any, rules: Mapping[str, Mapping[str, Any]]) -> None:
    if "schedule" not in doc:
        doc["schedule"] = tomlkit.table(is_super_table=True)
    section = doc["schedule"]
    for action in [name for name in section if name not in rules]:
        del section[action]
    for action, rule in rules.items():
        if action not in section:
            section[action] = tomlkit.table()
        table = section[action]
        for key in [name for name in table if name not in rule]:
            del table[key]
        for key, value in rule.items():
            if table.get(key) != value:
                table[key] = value
