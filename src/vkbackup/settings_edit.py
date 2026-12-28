"""What the web app may see and change in `vkbackup.toml`.

The site has no login, so whoever opens it can do all of this. Settings that choose where files go,
which programs run or who can reach the site are changed only in the file itself. So are unknown
ones: only what is listed here can change.

Lines that may contain a password are shown as `#:hidden 1`, and come back when the text is saved.
"""

from __future__ import annotations

import math
import re
import tomllib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError

from vkbackup.config import build_config, config_template
from vkbackup.errors import ConfigError
from vkbackup.logs import redact
from vkbackup.settings import may_be_secret, values_of

Keys = tuple[str, ...]

EDITABLE = frozenset(
    {
        "export.timezone", "export.owner_name",
        "scope.chat_kinds", "scope.include_chats", "scope.exclude_chats",
        "scope.attachment_types", "scope.own_uploads_only", "scope.date_from", "scope.date_to",
        "fetch.interval_s", "fetch.jitter_s", "fetch.per_host_interval_s", "fetch.max_attempts",
        "fetch.base_backoff_s", "fetch.max_backoff_s", "fetch.max_retry_after_s",
        "fetch.breaker_throttles", "fetch.breaker_errors", "fetch.breaker_denied",
        "fetch.timeout_s", "fetch.max_file_mb",
        "fetch.session.interval_s", "fetch.session.jitter_s",
        "metadata.sidecars",
        "enriched.enabled", "enriched.kinds", "enriched.max_mb",
        "viewer.thumb_cache_mb", "viewer.page_size", "viewer.prefer_enriched", "viewer.timezone",
        "publish.upload",
        "logging.level", "logging.console", "logging.progress_every",
    }
)  # fmt: skip
_DATES = ("scope.date_from", "scope.date_to")
_MARK = "#:hidden"
#: Characters to parse while a text is taken apart. A list with thousands of lines needs more.
_MAX_WORK = 3_000_000
#: Characters. Longer files are for an editor. Long lines and values take very long to check.
MAX_TEXT = 150_000
_MAX_LINE = 2000
_MAX_DOTS = 200
_MAX_NUMBER = 2**53
#: What the site may choose, so that no visitor gets the owner blocked by VK.
_LIMITS = {
    "fetch.interval_s": (0.5, 3600),
    "fetch.per_host_interval_s": (1, 3600),
    "fetch.session.interval_s": (2, 3600),
    "fetch.jitter_s": (0, 3600),
    "fetch.session.jitter_s": (0, 3600),
    "fetch.base_backoff_s": (5, 3600),
    "fetch.max_backoff_s": (60, 86400),
    "fetch.max_retry_after_s": (60, 86400),
    "fetch.max_attempts": (1, 10),
    "fetch.breaker_throttles": (1, 10),
    "fetch.breaker_errors": (1, 50),
    "fetch.breaker_denied": (1, 50),
    "fetch.timeout_s": (5, 600),
    "viewer.thumb_cache_mb": (1, 10_000_000),
}
_ZONES = ("export.timezone", "viewer.timezone")
#: Python takes these names where the system has such files, but the web app would not start.
_NO_ZONES = ("localtime", "posixrules", "factory")
_NO_ZONE_FOLDERS = ("posix/", "right/")
#: A comment with a value, or an item of a list that was turned off.
_VALUE = re.compile(r"""[="]|^[#\s]*'""")


class EditError(Exception):
    """`code` is for programs: `protected` or `locked` with the key, `invalid` with a message."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


@dataclass(frozen=True, slots=True)
class Masked:
    text: str
    lines: dict[str, str]  # the marker, and what it stands for
    values: dict[Keys, Any]  # the settings in these lines


def _leaves(node: dict[str, Any], prefix: Keys = ()) -> Iterator[tuple[Keys, Any]]:
    for name, value in node.items():
        if isinstance(value, dict) and value:
            yield from _leaves(value, (*prefix, name))
        else:
            yield (*prefix, name), value


def _settled(items: Iterable[tuple[Keys, Any]]) -> list[tuple[Keys, Any]]:
    return sorted((item for item in items if item[1] != {}), key=repr)


def _same(a: Any, b: Any) -> bool:
    return repr(a) == repr(b)  # `True` equals 1 otherwise


def _statements(text: str) -> Iterator[tuple[str, dict[str, Any]]] | None:
    """Every line with its data, or several lines that belong together. None if it is too much."""
    found: list[tuple[str, dict[str, Any]]] = []
    work, part = 0, ""
    for line in _lines(text):
        part += line
        work += len(part)
        if work > _MAX_WORK:
            return None
        try:
            data = tomllib.loads(part)
        except tomllib.TOMLDecodeError:
            continue
        found.append((part, data))
        part = ""
    return None if part else iter(found)


def _lines(text: str) -> list[str]:
    """Unlike `splitlines`, only at line ends of TOML."""
    lines = [f"{line}\n" for line in text.split("\n")]
    lines[-1] = lines[-1][:-1]
    return [line for line in lines if line]


@cache
def _harmless_comments() -> frozenset[str]:
    both = config_template() + config_template(container=True)
    return frozenset(line.strip() for line in both.splitlines() if line.startswith("#"))


def _suspicious(text: str) -> bool:
    if text.strip() in _harmless_comments():
        return False
    if redact(text) != text or "://" in text:
        return True
    # Whatever was turned off by a # may have been a password, under any name. A # inside of a
    # value looks the same here, which only hides more.
    return any(_VALUE.search(line[line.index("#") :]) for line in text.split("\n") if "#" in line)


def _is_small(text: str) -> bool:
    """Checked before anything is parsed."""
    return len(text) <= MAX_TEXT and all(
        len(line) <= _MAX_LINE and line.count(".") <= _MAX_DOTS for line in text.split("\n")
    )


def _has_small_values(data: dict[str, Any]) -> bool:
    """Several short lines can be one long value."""
    for keys, value in _leaves(data):
        for item in (*keys, *(value if isinstance(value, list) else (value,))):
            if isinstance(item, str) and len(item) > _MAX_LINE:
                return False
            if type(item) is int and abs(item) > _MAX_NUMBER:
                return False
    return True


def mask(text: str) -> Masked | None:
    """None if it is not certain that no password is left in it."""
    if _MARK in text or not _is_small(text):
        return None
    try:
        data = tomllib.loads(text)
        if not _has_small_values(data):
            return None
        cfg = build_config(tomllib.loads(text), Path("/"), {})
    except (tomllib.TOMLDecodeError, ConfigError):
        return None
    secret = {keys for keys, value in values_of(cfg) if may_be_secret(cfg, keys, value)}
    secret &= {keys[: len(s)] for keys, _ in _leaves(data) for s in secret}
    statements = _statements(text)
    if statements is None:
        return None
    shown: list[str] = []
    lines: dict[str, str] = {}
    values: dict[Keys, Any] = {}
    table: Keys = ()
    for part, found in statements:
        if part.lstrip().startswith("["):
            table = _table(found)
            here: list[tuple[Keys, Any]] = []
        else:
            here = [((*table, *keys), value) for keys, value in _leaves(found)]
        hidden = any(keys[: len(s)] == s for keys, _ in here for s in secret)
        if hidden or _suspicious(part):
            marker = f"{_MARK} {len(lines) + 1}"
            end = part[len(part.rstrip("\r\n")) :]
            lines[marker] = part[: len(part) - len(end)]
            values.update(here)
            part = marker + end
        shown.append(part)
    masked = Masked("".join(shown), lines, values)
    left = dict(_leaves(tomllib.loads(masked.text)))
    if any(keys[: len(s)] == s for keys in left for s in secret) or _MARK in repr(left):
        return None
    everything = {**left, **values}
    # Without empty tables: one is left where all settings of a table are hidden.
    if not _same(_settled(everything.items()), _settled(_leaves(data))):
        return None  # an array of tables, or something else that was not understood
    return masked


def _table(data: dict[str, Any]) -> Keys:
    keys: Keys = ()
    node: Any = data
    while isinstance(node, dict) and node:
        ((name, node),) = node.items()
        keys = (*keys, name)
    return keys


def with_text(old: str, new: str) -> str:
    """`new` with the hidden lines of `old` in their places. EditError if more has changed."""
    masked = mask(old)
    if masked is None:
        raise EditError("invalid", "this file can only be changed outside of the site")
    if not _is_small(new):
        raise EditError("invalid", f"too long: {MAX_TEXT} characters, {_MAX_LINE} in a line")
    try:
        visible = tomllib.loads(new)
    except tomllib.TOMLDecodeError as exc:
        raise EditError("invalid", f"not valid TOML: {exc}") from None
    if _MARK in repr(visible):  # in a text, where its content would be shown
        raise EditError("invalid", f"a line with {_MARK} belongs to no other setting")
    lines: list[str] = []
    used: set[str] = set()
    restored: set[int] = set()  # numbers of lines
    number = 0
    for line in _lines(new):
        bare = line.rstrip("\r\n")
        if _MARK in bare:
            if bare not in masked.lines or bare in used:
                raise EditError("invalid", f"leave the lines with {_MARK} as they are")
            used.add(bare)
            line = masked.lines[bare] + line[len(bare) :]
            restored.add(number)
        number += line.count("\n")
        lines.append(line)
    out = "".join(lines)
    try:
        after = dict(_leaves(tomllib.loads(out)))
    except tomllib.TOMLDecodeError:  # its message could name a hidden line
        raise EditError("invalid", f"leave the lines with {_MARK} where they are") from None
    seen = dict(_leaves(visible))
    if seen.keys() & masked.values.keys():  # or saving would tell whether a guess is right
        raise EditError("invalid", f"leave the lines with {_MARK} as they are")
    for keys, value in after.items():
        known = keys in seen and _same(seen[keys], value)
        if not known and not (keys in masked.values and _same(masked.values[keys], value)):
            raise EditError("invalid", f"leave the lines with {_MARK} where they are")
    before = dict(_leaves(tomllib.loads(old)))
    _check_protected(before, after)
    _check_limits(before, after)
    check_alone(out)
    # In another place, a line may no longer look like a password, and be shown to the next visitor.
    again = mask(out)
    if again is None or restored - _hidden_lines(again):
        raise EditError("invalid", f"leave the lines with {_MARK} where they are")
    return out


def _hidden_lines(masked: Masked) -> set[int]:
    """The numbers of the lines, in the file, where something hidden begins."""
    found, number = set(), 0
    for line in _lines(masked.text):
        if hidden := masked.lines.get(line.rstrip("\r\n")):
            found.add(number)
            number += hidden.count("\n")
        number += line.count("\n")
    return found


def _is_known_zone(name: str) -> bool:
    # Not `strip()`, which also removes control characters that the web app does not.
    name = name.strip(" ").lower() if name.isascii() else "?"
    good = re.fullmatch(r"[a-z0-9_+/:-]*", name) and name not in _NO_ZONES
    return bool(good) and not name.startswith(_NO_ZONE_FOLDERS)


def _check_limits(before: dict[Keys, Any], after: dict[Keys, Any]) -> None:
    """Only for what changes: by hand, the owner may choose anything."""
    if not _has_small_values({".".join(keys): value for keys, value in after.items()}):
        raise EditError("invalid", "a value is too long or too large")
    for keys, value in after.items():
        if keys in before and _same(before[keys], value):
            continue
        key = ".".join(keys)
        if isinstance(value, float) and not math.isfinite(value):
            raise EditError("invalid", f"{key}: must be a normal number")
        if key in _ZONES and not _is_known_zone(str(value)):
            raise EditError("invalid", f"{key}: use e.g. 'UTC+03:00' or 'Europe/Berlin'")
        if key == "logging.level" and not str(value).isascii():  # `upper()` makes I of a dotless i
            raise EditError("invalid", f"{key}: use e.g. 'INFO'")
        low, high = _LIMITS.get(key, (-math.inf, math.inf))
        if type(value) in (int, float) and not low <= value <= high:
            raise EditError(
                "invalid", f"{key}: from {low} to {high}; other values only in the file itself"
            )


def _check_protected(before: dict[Keys, Any], after: dict[Keys, Any]) -> None:
    for keys in sorted(before.keys() | after.keys()):
        key = ".".join(keys)
        if key in EDITABLE or keys[0] == "schedule":
            continue
        # An empty section says nothing, but an empty option can mean something to a plugin.
        empty = before.get(keys, {}) == {} and after.get(keys, {}) == {}
        if empty and "options" not in keys[:-1]:
            continue
        there = keys in before and keys in after
        if not there or not _same(before[keys], after[keys]):
            if "options" in keys:  # the name of an option is free text, so it is not repeated
                key = ".".join(keys[: keys.index("options") + 1])
            raise EditError("protected", key)


def check_alone(text: str) -> None:
    """Without the environment, which could cover a mistake until the variable is removed."""
    try:
        build_config(tomllib.loads(text), Path("/"), {})
    except ConfigError as exc:
        raise EditError("invalid", redact(str(exc))) from None


def with_values(text: str, values: object) -> str:
    """The same file with these settings. None removes one, so that its default counts."""
    if not isinstance(values, dict) or not values:
        raise EditError("invalid", "no settings")
    wanted = tomllib.loads(text)
    before = dict(_leaves(wanted))
    changes: dict[Keys, Any] = {}
    for key, value in values.items():
        if key not in EDITABLE:
            raise EditError("protected", str(key))
        items = value if isinstance(value, list) else [value]
        if any(type(item) not in (str, int, float, bool) for item in items) and value is not None:
            raise EditError("invalid", f"{key}: unknown kind of value")
        if any(isinstance(item, str) and _MARK in item for item in items):
            raise EditError("invalid", f"{key}: must not contain {_MARK}")
        if key in _DATES and value is not None:
            try:
                value = date.fromisoformat(value)
            except (TypeError, ValueError):
                raise EditError("invalid", f"{key}: expected a date such as 2020-01-31") from None
        changes[tuple(key.split("."))] = value
    _check_limits(before, {keys: value for keys, value in changes.items() if value is not None})
    try:
        doc = tomlkit.parse(text)
        for keys, value in changes.items():
            _change(wanted, keys, value, dict)
            _change(doc, keys, _in_lines(value), tomlkit.table)
        out = tomlkit.dumps(doc)
        good = _same(_settled(_leaves(tomllib.loads(out))), _settled(_leaves(wanted)))
    except (TOMLKitError, ValueError, KeyError, TypeError, AttributeError):
        good = False
    if not good:
        raise EditError("invalid", "this file cannot be changed here; edit it by hand")
    if "\r\n" in text and "\n" not in text.replace("\r\n", ""):
        out = out.replace("\r\n", "\n").replace("\n", "\r\n")
    check_alone(out)  # first, because `mask` takes no wrong file either, but gives no reason
    if mask(out) is None and mask(text) is not None:  # the site could not show it any more
        raise EditError("invalid", "too long for the site; edit the file by hand")
    return out


def _in_lines(value: Any) -> Any:
    if not isinstance(value, list) or len(value) <= 5:
        return value
    array = tomlkit.array()
    array.extend(value)
    return array.multiline(True)


def _change(node: Any, keys: Keys, value: Any, table: Any) -> None:
    for name in keys[:-1]:
        if name not in node:
            if value is None:
                return
            node[name] = table()
        node = node[name]
    if value is None:
        if keys[-1] in node:
            del node[keys[-1]]
    elif keys[-1] not in node or not _same(node[keys[-1]], value):
        node[keys[-1]] = value
