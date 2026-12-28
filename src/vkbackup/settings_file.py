"""Changes `vkbackup.toml` for a program, so that people can still edit it by hand.

Comments stay, a wrong file is never saved, and what somebody else wrote is not replaced.
"""

from __future__ import annotations

import errno
import hashlib
import hmac
import os
import re
import secrets
import shutil
import tempfile
import threading
import tomllib
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError

from vkbackup.config import build_config
from vkbackup.errors import ConfigError, RefusedError

_saving = threading.Lock()
#: The site shows versions. With a plain hash, a visitor could test passwords for hidden lines.
_KEY = secrets.token_bytes(32)
#: The file of the image, and a copy to compare it with. Changes would be lost with the container.
_IMAGE_FILE = Path("/etc/vkbackup/vkbackup.toml")
_IMAGE_COPY = Path("/usr/local/share/vkbackup/container.toml")


def _version(data: bytes) -> str:
    return hmac.new(_KEY, data, hashlib.sha256).hexdigest()


def read(path: Path) -> tuple[str, str]:
    """The text and its version, which `save` wants back. Another process has other versions."""
    data = path.read_bytes()
    try:
        return data.decode("utf-8"), _version(data)
    except UnicodeDecodeError:
        raise ConfigError(f"{path}: not UTF-8") from None


def _of_the_image(target: Path, data: bytes) -> bool:
    return target == _IMAGE_FILE and _IMAGE_COPY.is_file() and _IMAGE_COPY.read_bytes() == data


def is_writable(path: Path) -> bool:
    """Whether `save` will probably work. A file that is itself a mount looks writable too."""
    target = path.resolve()
    return os.access(target.parent, os.W_OK) and not _of_the_image(target, target.read_bytes())


def save(
    path: Path,
    text: str,
    version: str,
    env: Mapping[str, str] | None = None,
    *,
    keep: bool = True,
) -> str:
    """Returns the new version. RefusedError if the file is not the one with `version` any more.

    With `keep`, the version before stays next to it.
    """
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"not valid TOML: {exc}") from None
    build_config(data, path.absolute().parent, env)
    new = text.encode("utf-8")
    with _saving:
        old = path.read_bytes()

        def check() -> None:
            if _version(path.read_bytes()) != version:
                raise RefusedError("changed")

        check()
        if new != old:
            target = path.resolve()
            if _of_the_image(target, old):
                raise OSError(errno.EROFS, "belongs to the image")
            if keep:
                write_atomic(target.with_name(f"{target.name}.previous"), old, like=target)
            write_atomic(target, new, like=target, check=check)
    return _version(new)


def write_atomic(
    path: Path,
    data: bytes,
    like: Path | None = None,
    check: Callable[[], None] = lambda: None,
) -> None:
    """All or nothing. Only for the owner, or with the mode and owner of `like`.

    `check` can still refuse it in the last moment.
    """
    handle, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".part", dir=path.parent)
    part = Path(name)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if like:
            owner = like.stat()
            with suppress(OSError):  # only root may do this
                os.chown(part, owner.st_uid, owner.st_gid)
            shutil.copymode(like, part)
        check()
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
            if "\r\n" in text and not re.search(r"(?<!\r)\n", text):
                out = re.sub(r"(?<!\r)\n", "\r\n", out)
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
