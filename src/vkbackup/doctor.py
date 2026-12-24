"""`vkbackup doctor`: find problems before a long run does."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from importlib.util import find_spec

from vkbackup import plugins
from vkbackup.config import Config
from vkbackup.enrichers import load_enrichers
from vkbackup.errors import VkBackupError
from vkbackup.export import VkExport, infer_timezone, open_export
from vkbackup.session import add_cookies, check_login, is_configured, load_cookies
from vkbackup.storage import StorageBackend, create_backends, public_name
from vkbackup.throttle import Policy, PoliteClient


@dataclass(frozen=True, slots=True)
class Check:
    level: str  # ok | warn | fail
    name: str
    message: str


def guess_timezone(cfg: Config) -> str | None:
    with open_export(cfg.export_path) as source:
        return infer_timezone(VkExport(source, cfg.tz, cfg.export.owner_name))


def _export(cfg: Config) -> Check:
    guess = guess_timezone(cfg)
    if guess and guess != cfg.export.timezone:
        return Check(
            "warn", "export", f"readable; timezone is {cfg.export.timezone}, archive says {guess}"
        )
    return Check("ok", "export", f"readable; timezone {cfg.export.timezone}")


def _describe(backend: StorageBackend, name: str) -> str:
    shown = public_name(backend.identity)
    return f"{shown} (id {public_name(name)!r})" if name else shown


def _storage(cfg: Config) -> Iterator[Check]:
    primary, enriched = create_backends(cfg)
    primary.check()
    yield Check("ok", "storage", _describe(primary, cfg.storage.id))
    if cfg.enriched.enabled:
        if enriched is not primary:
            enriched.check()
        yield Check(
            "ok",
            "enriched",
            f"{_describe(enriched, cfg.enriched.id)}, template {cfg.enriched.template}",
        )


def _tools(cfg: Config) -> Iterator[Check]:
    if cfg.enriched.enabled:
        for enricher in load_enrichers():
            if problem := enricher.problem():
                yield Check("warn", "tools", f"no enriched copies from {enricher.name}: {problem}")
    if shutil.which("ffmpeg") is None:
        yield Check("warn", "tools", "ffmpeg not found; videos may come in a lower quality")
    if find_spec("yt_dlp") is None:
        yield Check("warn", "tools", "yt-dlp not installed; videos cannot be fetched")
    for group in (plugins.STORAGE_GROUP, plugins.RESOLVER_GROUP, plugins.ENRICHER_GROUP):
        for entry in plugins.discover(group):
            yield Check("ok", "plugin", f"{group}: {entry.name}")


def _session(cfg: Config) -> Check:
    cookies = load_cookies(cfg.fetch.session)
    client = PoliteClient(Policy.for_session(cfg.fetch), user_agent=cfg.fetch.session.user_agent)
    add_cookies(client.session, cookies)
    check_login(client)
    return Check("ok", "session", "logged in")


def _guard(name: str, check: Callable[[], Check | Iterator[Check]]) -> Iterator[Check]:
    try:
        result = check()
        if isinstance(result, Check):
            yield result
        else:
            yield from result
    except VkBackupError as exc:
        yield Check("fail", name, str(exc))


def run_checks(cfg: Config, *, offline: bool = False) -> Iterator[Check]:
    yield Check("ok", "config", "valid")
    yield from _guard("export", lambda: _export(cfg))
    yield from _guard("tools", lambda: _tools(cfg))
    if offline:
        return
    yield from _guard("storage", lambda: _storage(cfg))
    if is_configured(cfg.fetch.session):
        yield from _guard("session", lambda: _session(cfg))
    else:
        yield Check(
            "warn", "session", "not configured; videos, documents and older photos need one"
        )
