"""Discovery of built-in and third-party components through entry points."""

from __future__ import annotations

from importlib.metadata import EntryPoint, entry_points
from typing import Any, TypeVar

from vkbackup.errors import ConfigError

STORAGE_GROUP = "vkbackup.storage"
RESOLVER_GROUP = "vkbackup.resolvers"
ENRICHER_GROUP = "vkbackup.enrichers"

T = TypeVar("T")


def discover(group: str) -> list[EntryPoint]:
    return sorted(entry_points(group=group), key=lambda ep: ep.name)


def _load(entry: EntryPoint, base: type[T]) -> type[T]:
    try:
        obj: Any = entry.load()
    except Exception as exc:
        raise ConfigError(f"plugin {entry.name!r} ({entry.value}) failed to load: {exc}") from exc
    if not (isinstance(obj, type) and issubclass(obj, base)):
        raise ConfigError(f"plugin {entry.name!r} ({entry.value}) is not a {base.__name__}")
    return obj


def load_all(group: str, base: type[T]) -> list[type[T]]:
    return [_load(entry, base) for entry in discover(group)]


def load_named(group: str, base: type[T], name: str, builtin: dict[str, type[T]]) -> type[T]:
    """A built-in by name, otherwise a plugin. Built-in names cannot be overridden."""
    if name in builtin:
        return builtin[name]
    found = discover(group)
    for entry in found:
        if entry.name == name:
            return _load(entry, base)
    known = ", ".join(sorted([*builtin, *(e.name for e in found)]))
    raise ConfigError(f"unknown backend {name!r}; available: {known}")
