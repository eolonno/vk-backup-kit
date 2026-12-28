"""What the web app may see and change in `vkbackup.toml`.

The site has no login, so whoever opens it can do all of this. Settings that choose where files go,
which programs run or who can reach the site are changed only in the file itself. So are unknown
ones: only what is listed here can change.

Lines that may contain a password are shown as `#:hidden 1`, and come back when the text is saved.
"""

from __future__ import annotations

import math
import tomllib
from collections import Counter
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
        "export.timezone", "export.owner_name", "export.index_text",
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
#: Characters. Longer files are for an editor.
MAX_TEXT = 150_000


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


def _suspicious(text: str, table: Keys) -> bool:
    line = text.strip()
    if line in _harmless_comments():
        return False
    if redact(line) != line or "://" in line:
        return True
    # A storage may have been turned off by a # in front of its password.
    return line.startswith("#") and "=" in line and table[:1] in (("storage",), ("enriched",))


def mask(text: str) -> Masked | None:
    """None if it is not certain that no password is left in it."""
    if _MARK in text:
        return None
    try:
        data = tomllib.loads(text)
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
        if hidden or _suspicious(part, table):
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
    try:
        visible = tomllib.loads(new)
    except tomllib.TOMLDecodeError as exc:
        raise EditError("invalid", f"not valid TOML: {exc}") from None
    if _MARK in repr(visible):  # in a text, where its content would be shown
        raise EditError("invalid", f"a line with {_MARK} belongs to no other setting")
    lines, used = [], set()
    for line in _lines(new):
        bare = line.rstrip("\r\n")
        if _MARK in bare:
            if bare not in masked.lines or bare in used:
                raise EditError("invalid", f"leave the lines with {_MARK} as they are")
            used.add(bare)
            line = masked.lines[bare] + line[len(bare) :]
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
    _check_protected(dict(_leaves(tomllib.loads(old))), after)
    check_alone(out)
    # In another place, a line may no longer look like a password, and be shown to the next visitor.
    again = mask(out)
    kept = Counter(masked.lines[marker] for marker in used)
    if again is None or kept - Counter(again.lines.values()):
        raise EditError("invalid", f"leave the lines with {_MARK} where they are")
    return out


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
    changes: dict[Keys, Any] = {}
    for key, value in values.items():
        if key not in EDITABLE:
            raise EditError("protected", str(key))
        items = value if isinstance(value, list) else [value]
        if any(type(item) not in (str, int, float, bool) for item in items) and value is not None:
            raise EditError("invalid", f"{key}: unknown kind of value")
        if any(isinstance(item, float) and not math.isfinite(item) for item in items):
            raise EditError("invalid", f"{key}: must be a normal number")
        if key in _DATES and value is not None:
            try:
                value = date.fromisoformat(value)
            except (TypeError, ValueError):
                raise EditError("invalid", f"{key}: expected a date such as 2020-01-31") from None
        changes[tuple(key.split("."))] = value
    try:
        doc = tomlkit.parse(text)
        for keys, value in changes.items():
            _change(wanted, keys, value, dict)
            _change(doc, keys, value, tomlkit.table)
        out = tomlkit.dumps(doc)
        good = _same(_settled(_leaves(tomllib.loads(out))), _settled(_leaves(wanted)))
    except (TOMLKitError, ValueError, KeyError, TypeError, AttributeError):
        good = False
    if not good:
        raise EditError("invalid", "this file cannot be changed here; edit it by hand")
    if "\r\n" in text and "\n" not in text.replace("\r\n", ""):
        out = out.replace("\r\n", "\n").replace("\n", "\r\n")
    return out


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
