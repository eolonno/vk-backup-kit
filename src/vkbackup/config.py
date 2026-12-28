"""TOML configuration, validated into frozen dataclasses.

Every error names the offending key (``fetch.jitter_s``) so that a typo is easy to fix.
Relative paths are resolved against the directory of the config file.
"""

from __future__ import annotations

import dataclasses
import difflib
import os
import re
import tomllib
import types
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from importlib import resources
from pathlib import Path
from typing import Any, TypeVar, Union, get_args, get_origin, get_type_hints
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from vkbackup.errors import ConfigError
from vkbackup.layout import ENRICHED_VARS, ORIGINAL_VARS, Template
from vkbackup.models import CATEGORIES, CHAT_KINDS, MEDIA_KINDS
from vkbackup.schedule import ScheduleConfig, as_tables, parse_schedule

DEFAULT_CONFIG_NAME = "vkbackup.toml"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_OFFSET_RE = re.compile(r"(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?", re.IGNORECASE)

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class ExportConfig:
    path: Path | None = None
    timezone: str = "UTC+03:00"
    owner_name: str = ""
    index_text: bool = True


@dataclass(frozen=True, slots=True)
class StateConfig:
    dir: Path = Path("state")


@dataclass(frozen=True, slots=True)
class ScopeConfig:
    chat_kinds: tuple[str, ...] = CHAT_KINDS
    include_chats: tuple[int | str, ...] = ()
    exclude_chats: tuple[int | str, ...] = ()
    attachment_types: tuple[str, ...] = ()
    own_uploads_only: bool = False
    date_from: date | None = None
    date_to: date | None = None


@dataclass(frozen=True, slots=True)
class SessionConfig:
    cookies_file: Path | None = None
    browser: str = ""
    profile: str = ""
    interval_s: float = 5.0
    jitter_s: float = 5.0
    user_agent: str = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"


@dataclass(frozen=True, slots=True)
class FetchConfig:
    interval_s: float = 1.0
    jitter_s: float = 1.0
    per_host_interval_s: float = 3.0
    max_attempts: int = 4
    base_backoff_s: float = 10.0
    max_backoff_s: float = 300.0
    max_retry_after_s: float = 900.0
    breaker_throttles: int = 3
    breaker_errors: int = 15
    breaker_denied: int = 15
    timeout_s: float = 30.0
    max_file_mb: int = 0
    user_agent: str = (
        "Mozilla/5.0 (compatible; vk-backup-kit; +https://github.com/eolonno/vk-backup-kit)"
    )
    session: SessionConfig = field(default_factory=SessionConfig)


@dataclass(frozen=True, slots=True)
class StorageConfig:
    backend: str = "local"
    id: str = ""
    layout: str = "objects/sha256/{sha2}/{sha256}.{ext}"
    spool_mb: int = 200
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MetadataConfig:
    sidecars: bool = True


@dataclass(frozen=True, slots=True)
class EnrichedConfig:
    enabled: bool = False
    backend: str = ""
    id: str = ""
    prefix: str = "enriched"
    template: str = "{chat_group}/{sha256}.{ext}"
    kinds: tuple[str, ...] = ("photo", "video")
    max_mb: int = 2048
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ViewerConfig:
    host: str = "127.0.0.1"
    port: int = 8080
    cache_dir: Path | None = None
    thumb_cache_mb: int = 500
    page_size: int = 50
    prefer_enriched: bool = True
    timezone: str = ""
    allowed_hosts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PublishConfig:
    path: Path | None = None
    upload: bool = False
    remote_path: str = "catalog/catalog.sqlite"


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    import_dir: Path | None = None
    status_file: Path | None = None
    socket: Path | None = None
    poll_s: float = 5.0
    settle_s: float = 30.0
    max_upload_mb: int = 10_000


@dataclass(frozen=True, slots=True)
class LoggingConfig:
    level: str = "INFO"
    console: str = "human"
    json_file: Path | None = None
    metrics_file: Path | None = None
    progress_every: int = 50


@dataclass(frozen=True, slots=True)
class Config:
    export: ExportConfig = field(default_factory=ExportConfig)
    state: StateConfig = field(default_factory=StateConfig)
    scope: ScopeConfig = field(default_factory=ScopeConfig)
    fetch: FetchConfig = field(default_factory=FetchConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    metadata: MetadataConfig = field(default_factory=MetadataConfig)
    enriched: EnrichedConfig = field(default_factory=EnrichedConfig)
    viewer: ViewerConfig = field(default_factory=ViewerConfig)
    publish: PublishConfig = field(default_factory=PublishConfig)
    worker: WorkerConfig = field(default_factory=WorkerConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    base_dir: Path = field(default_factory=Path.cwd)

    @property
    def tz(self) -> tzinfo:
        return parse_timezone(self.export.timezone)

    @property
    def viewer_tz(self) -> tzinfo:
        return parse_timezone(self.viewer.timezone or self.export.timezone)

    @property
    def export_path(self) -> Path:
        if self.export.path is None:
            raise ConfigError("export.path: not set (config file or VKBACKUP_EXPORT)")
        return self.export.path


def parse_timezone(text: str) -> tzinfo:
    """'UTC+03:00', '+3', 'UTC' or an IANA name such as 'Europe/Berlin'."""
    value = text.strip()
    if value.upper() in ("UTC", "GMT", "Z"):
        return timezone.utc  # noqa: UP017 - isoformat must yield +00:00
    if match := _OFFSET_RE.fullmatch(value):
        hours, minutes = int(match[2]), int(match[3] or 0)
        if hours > 14 or minutes > 59:
            raise ValueError(f"offset out of range: {text!r}")
        delta = timedelta(hours=hours, minutes=minutes)
        return timezone(-delta if match[1] == "-" else delta)
    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValueError(
            f"unknown timezone {text!r}; use e.g. 'UTC+03:00' or 'Europe/Berlin'"
        ) from exc


# -- generic conversion -----------------------------------------------------------------


def _type_name(value: object) -> str:
    return {"str": "string", "int": "integer", "dict": "table", "list": "array"}.get(
        type(value).__name__, type(value).__name__
    )


def _expect(ok: bool, where: str, wanted: str, value: object) -> None:
    if not ok:
        # Tables, arrays and what stands in their place can hold a password.
        secret = "password" in where or wanted == "a table" or isinstance(value, dict | list)
        shown = "" if secret else f" ({value!r})"
        raise ConfigError(f"{where}: expected {wanted}, got {_type_name(value)}{shown}")


def _convert(tp: Any, value: Any, where: str, base: Path) -> Any:
    origin = get_origin(tp)
    if dataclasses.is_dataclass(tp) and isinstance(tp, type):
        return _build(tp, value, where, base)
    if origin in (Union, types.UnionType):
        options = [a for a in get_args(tp) if a is not type(None)]
        if len(options) == 1:
            return None if value == "" else _convert(options[0], value, where, base)
        _expect(type(value) in options, where, "integer or string", value)
        return value
    if origin is tuple:
        _expect(isinstance(value, list), where, "an array", value)
        item = get_args(tp)[0]
        return tuple(_convert(item, v, f"{where}[{i}]", base) for i, v in enumerate(value))
    if origin is dict:
        _expect(isinstance(value, dict), where, "a table", value)
        return dict(value)
    if tp is Path:
        _expect(isinstance(value, str) and value != "", where, "a path string", value)
        return resolve_path(value, base)
    if tp is date:
        if isinstance(value, str):
            try:
                return date.fromisoformat(value)
            except ValueError:
                raise ConfigError(f"{where}: expected a YYYY-MM-DD date, got {value!r}") from None
        _expect(isinstance(value, date) and not isinstance(value, datetime), where, "a date", value)
        return value
    if tp is bool:
        _expect(isinstance(value, bool), where, "true or false", value)
        return value
    if tp is float:
        _expect(
            isinstance(value, int | float) and not isinstance(value, bool), where, "a number", value
        )
        return float(value)
    if tp is int:
        _expect(isinstance(value, int) and not isinstance(value, bool), where, "an integer", value)
        return value
    _expect(isinstance(value, str), where, "a string", value)
    return value


LOGIN_REMOVED = "the login was removed; delete this setting, and keep the site in a private network"
_REMOVED = {
    "viewer.basic_auth_user": LOGIN_REMOVED,
    "viewer.basic_auth_password": LOGIN_REMOVED,
}


def _build(cls: type[T], data: Any, where: str, base: Path) -> T:
    _expect(isinstance(data, dict), where or "config", "a table", data)
    hints = get_type_hints(cls)
    known = {f.name for f in dataclasses.fields(cls) if f.name != "base_dir"}  # type: ignore[arg-type]
    kwargs: dict[str, Any] = {}
    for key, value in data.items():
        path = f"{where}.{key}" if where else key
        if path in _REMOVED:
            raise ConfigError(f"{path}: {_REMOVED[path]}")
        if key not in known:
            close = difflib.get_close_matches(key, known, n=1)
            hint = f"; did you mean {close[0]!r}?" if close else ""
            raise ConfigError(f"{path}: unknown key{hint}")
        kwargs[key] = _convert(hints[key], value, path, base)
    return cls(**kwargs)


def resolve_path(value: str, base: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else base / path


# -- semantic validation ----------------------------------------------------------------


def _check(ok: bool, where: str, message: str) -> None:
    if not ok:
        raise ConfigError(f"{where}: {message}")


def _check_choices(values: tuple[str, ...], allowed: tuple[str, ...], where: str) -> None:
    for i, value in enumerate(values):
        _check(value in allowed, f"{where}[{i}]", f"{value!r} is not one of {', '.join(allowed)}")


def _validate(cfg: Config) -> None:
    try:
        parse_timezone(cfg.export.timezone)
    except ValueError as exc:
        raise ConfigError(f"export.timezone: {exc}") from exc
    scope = cfg.scope
    _check_choices(scope.chat_kinds, CHAT_KINDS, "scope.chat_kinds")
    _check_choices(scope.attachment_types, CATEGORIES, "scope.attachment_types")
    if scope.date_from and scope.date_to:
        _check(scope.date_from <= scope.date_to, "scope.date_from", "is after scope.date_to")

    fetch = cfg.fetch
    for owner, prefix in ((fetch, "fetch"), (fetch.session, "fetch.session")):
        for f in dataclasses.fields(owner):
            value = getattr(owner, f.name)
            if isinstance(value, int | float):
                _check(value >= 0, f"{prefix}.{f.name}", "must not be negative")
    for name in ("max_attempts", "breaker_throttles", "breaker_errors", "breaker_denied"):
        _check(getattr(fetch, name) >= 1, f"fetch.{name}", "must be at least 1")
    _check(fetch.timeout_s > 0, "fetch.timeout_s", "must be greater than 0")
    _check(
        not (fetch.session.cookies_file and fetch.session.browser),
        "fetch.session",
        "set either cookies_file or browser, not both",
    )

    for section, name in (("storage", cfg.storage.id), ("enriched", cfg.enriched.id)):
        _check(name == name.strip(), f"{section}.id", "must not start or end with a space")
    _check(cfg.storage.spool_mb >= 1, "storage.spool_mb", "must be at least 1")
    layout = Template(cfg.storage.layout, ORIGINAL_VARS, "storage.layout")
    _check("sha256" in layout.fields, "storage.layout", "must contain {sha256}")
    Template(cfg.enriched.template, ENRICHED_VARS, "enriched.template")
    _check_choices(cfg.enriched.kinds, MEDIA_KINDS, "enriched.kinds")
    _check(cfg.enriched.max_mb >= 0, "enriched.max_mb", "must not be negative")
    prefix = cfg.enriched.prefix
    _check(
        prefix == prefix.strip("/") and ".." not in prefix.split("/") and "\\" not in prefix,
        "enriched.prefix",
        "must be a plain relative folder such as 'enriched'",
    )
    if cfg.enriched.enabled and not cfg.enriched.backend:
        _check(
            prefix != "",
            "enriched.prefix",
            "must not be empty when enriched copies share the storage backend",
        )
        _check(
            not cfg.storage.layout.startswith(f"{prefix}/"),
            "enriched.prefix",
            "overlaps storage.layout",
        )
        _check(
            not cfg.enriched.options, "enriched.options", "needs enriched.backend to be set as well"
        )
        _check(not cfg.enriched.id, "enriched.id", "needs enriched.backend to be set as well")

    remote_path = cfg.publish.remote_path
    _check(
        re.fullmatch(r"(?!.*(?:^|/)\.{0,2}(?:/|$))[^\\]+", remote_path) is not None,
        "publish.remote_path",
        "must be a relative path such as 'catalog/catalog.sqlite'",
    )

    _check(cfg.worker.poll_s >= 1, "worker.poll_s", "must be at least 1")
    _check(cfg.worker.poll_s <= 86400, "worker.poll_s", "must be at most 86400")
    _check(cfg.worker.settle_s >= 0, "worker.settle_s", "must not be negative")
    _check(cfg.worker.max_upload_mb >= 1, "worker.max_upload_mb", "must be at least 1")

    for action, rule in as_tables(cfg.schedule.rules()).items():
        try:
            parse_schedule({action: rule})
        except ValueError as exc:
            raise ConfigError(f"schedule.{action}: {exc}") from exc

    viewer = cfg.viewer
    _check(0 <= viewer.port <= 65535, "viewer.port", "must be between 0 and 65535")
    _check(viewer.thumb_cache_mb >= 1, "viewer.thumb_cache_mb", "must be at least 1")
    _check(1 <= viewer.page_size <= 200, "viewer.page_size", "must be between 1 and 200")
    for i, name in enumerate(viewer.allowed_hosts):
        _check(
            re.fullmatch(r"[^\s:/]+", name) is not None,
            f"viewer.allowed_hosts[{i}]",
            "must be a name such as vk.example.org, without https:// and port",
        )
    if viewer.timezone:
        try:
            parse_timezone(viewer.timezone)
        except ValueError as exc:
            raise ConfigError(f"viewer.timezone: {exc}") from exc

    _check(
        cfg.logging.level.upper() in LOG_LEVELS,
        "logging.level",
        f"must be one of {', '.join(LOG_LEVELS)}",
    )
    _check(
        cfg.logging.console in ("human", "plain", "json"),
        "logging.console",
        "must be human, plain or json",
    )
    _check(cfg.logging.progress_every >= 1, "logging.progress_every", "must be at least 1")


# -- loading ----------------------------------------------------------------------------

#: Environment variable -> config key. Values win over the file.
ENV_KEYS = {
    "VKBACKUP_EXPORT": ("export", "path"),
    "VKBACKUP_TIMEZONE": ("export", "timezone"),
    "VKBACKUP_STATE_DIR": ("state", "dir"),
    "VKBACKUP_COOKIES": ("fetch", "session", "cookies_file"),
    "VKBACKUP_LOG_LEVEL": ("logging", "level"),
    "VKBACKUP_STORAGE_BACKEND": ("storage", "backend"),
    "VKBACKUP_STORAGE_ID": ("storage", "id"),
    "VKBACKUP_ENRICHED": ("enriched", "enabled"),
    "VKBACKUP_PUBLISH_PATH": ("publish", "path"),
    "VKBACKUP_PUBLISH_UPLOAD": ("publish", "upload"),
    "VKBACKUP_PUBLISH_REMOTE_PATH": ("publish", "remote_path"),
    "VKBACKUP_IMPORT_DIR": ("worker", "import_dir"),
    "VKBACKUP_STATUS_FILE": ("worker", "status_file"),
    "VKBACKUP_WORKER_SOCKET": ("worker", "socket"),
    "VKBACKUP_WORKER_MAX_UPLOAD_MB": ("worker", "max_upload_mb"),
    "VKBACKUP_VIEWER_HOST": ("viewer", "host"),
    "VKBACKUP_VIEWER_PORT": ("viewer", "port"),
    "VKBACKUP_VIEWER_CACHE_DIR": ("viewer", "cache_dir"),
    "VKBACKUP_VIEWER_THUMB_CACHE_MB": ("viewer", "thumb_cache_mb"),
    "VKBACKUP_VIEWER_PAGE_SIZE": ("viewer", "page_size"),
    "VKBACKUP_VIEWER_PREFER_ENRICHED": ("viewer", "prefer_enriched"),
    "VKBACKUP_VIEWER_TIMEZONE": ("viewer", "timezone"),
    "VKBACKUP_VIEWER_ALLOWED_HOSTS": ("viewer", "allowed_hosts"),
}


def _env_value(name: str, keys: tuple[str, ...], text: str) -> Any:
    """Convert to the type of the config key."""
    hint: Any = Config
    for key in keys:
        hint = get_type_hints(hint)[key]
    if hint is Path or Path in get_args(hint):
        return str(Path(text).expanduser().absolute())
    if get_origin(hint) is tuple:
        return [item.strip() for item in text.split(",") if item.strip()]
    if hint is bool:
        choices = {"true": True, "1": True, "false": False, "0": False}
        _check(text.lower() in choices, name, "must be true or false")
        return choices[text.lower()]
    if hint is int:
        _check(text.strip().isdecimal(), name, "must be a whole number")
        return int(text)
    return text


def _apply_env(data: dict[str, Any], env: Mapping[str, str]) -> dict[tuple[str, ...], str]:
    """Put the variables into the data. Returns which variable set which key."""
    used: dict[tuple[str, ...], str] = {}

    def put(name: str, keys: tuple[str, ...], value: Any) -> None:
        node = data
        for key in keys[:-1]:
            node = node.setdefault(key, {})
            if not isinstance(node, dict):
                return  # reported as a type error by the validation that follows
        node[keys[-1]] = value
        used[keys] = name

    in_file = data.get("storage", {})
    chosen = env.get("VKBACKUP_STORAGE_BACKEND")
    if isinstance(in_file, dict) and chosen and chosen != in_file.get("backend", "local"):
        for key in ("options", "id"):  # they belong to the other backend
            in_file.pop(key, None)
    for name, keys in ENV_KEYS.items():
        if value := env.get(name):
            put(name, keys, _env_value(name, keys, value))
    storage = data.get("storage", {})
    backend = storage.get("backend", "local") if isinstance(storage, dict) else None
    if (value := env.get(name := "VKBACKUP_STORAGE_PATH")) and backend == "local":
        put(name, ("storage", "options", "path"), str(Path(value).expanduser().absolute()))
    if (value := env.get(name := "VKBACKUP_RCLONE_REMOTE")) and backend == "rclone":
        put(name, ("storage", "options", "remote"), value)
    if value := env.get(name := "VKBACKUP_RCLONE_CONFIG"):
        for section in ("storage", "enriched"):
            node = data.get(section)
            if isinstance(node, dict) and node.get("backend") == "rclone":
                config = str(Path(value).expanduser().absolute())
                put(name, (section, "options", "config"), config)
    return used


def build_config(
    data: dict[str, Any], base_dir: Path, env: Mapping[str, str] | None = None
) -> Config:
    """Validate parsed TOML data."""
    _apply_env(data, os.environ if env is None else env)
    cfg = _build(Config, data, "", base_dir)
    state = cfg.state
    if not state.dir.is_absolute():
        state = StateConfig(base_dir / state.dir)
    cfg = dataclasses.replace(cfg, base_dir=base_dir, state=state)
    _validate(cfg)
    return cfg


def _read(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        raise ConfigError(f"{path}: not found; create one with `vkbackup init`") from None
    except OSError as exc:
        raise ConfigError(f"{path}: {exc.strerror}") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: invalid TOML: {exc}") from exc


def load_config(path: Path, env: Mapping[str, str] | None = None) -> Config:
    return build_config(_read(path), path.absolute().parent, env)


def load_with_sources(
    path: Path, env: Mapping[str, str] | None = None
) -> tuple[Config, dict[tuple[str, ...], str]]:
    """Also what sets each key: the name of a variable, or "" for the file.

    Keys with their default are missing.
    """
    env = os.environ if env is None else env
    data = _read(path)
    used = _apply_env(data, env)
    cfg = build_config(data, path.absolute().parent, env)  # the same variables again
    return cfg, {keys: used.get(keys, "") for keys in _leaves(data, ())}


def _leaves(node: dict[str, Any], prefix: tuple[str, ...]) -> Iterator[tuple[str, ...]]:
    for name, value in node.items():
        keys = (*prefix, name)
        if isinstance(value, dict) and "options" not in prefix:
            yield from _leaves(value, keys)
        else:
            yield keys


def config_template(container: bool = False) -> str:
    """The commented example that `vkbackup init` writes."""
    text = resources.files("vkbackup").joinpath("config_template.toml").read_text("utf-8")
    return _for_containers(text) if container else text


#: Places inside the containers, which compose.yaml sets.
_CONTAINER_PLACES = {
    "export.path", "state.dir", "storage.options.path", "viewer.host", "viewer.port",
    "viewer.cache_dir", "publish.path", "worker.import_dir", "worker.status_file", "worker.socket",
}  # fmt: skip
_CONTAINER_LINES = {
    "publish.upload": "upload = true",
    "logging.console": 'console = "plain"',
    "storage.options.config": '# config = "rclone.conf"',
    "fetch.session.cookies_file": '# cookies_file = "/import/cookies.txt"',
    # Not next to the settings file, where most containers cannot write.
    "logging.json_file": '# json_file = "/data/logs/events.jsonl"',
    "logging.metrics_file": '# metrics_file = "/data/metrics.json"',
}


def _for_containers(text: str) -> str:
    """Without the places that compose.yaml sets, and with the defaults of the containers."""
    lines: list[str] = []
    table = ""
    for line in text.splitlines():
        if m := re.match(r"(?:# )?\[([a-z.]+)\]$", line):
            table = m[1]
        elif m := re.match(r"(?:# )?([a-z_]+) = ", line):
            key = f"{table}.{m[1]}"
            if key in _CONTAINER_PLACES:
                while re.match(r"# (?![a-z_]+ = )", lines[-1]):  # the comment on this key
                    lines.pop()
                continue
            line = _CONTAINER_LINES.get(key, line)
        lines.append(line)
    text = "\n".join(lines) + "\n"
    text = text.replace("[state]\n\n", "")  # nothing is left in it
    text = text.replace(" `vkbackup doctor --infer-tz` can guess it.", "")  # needs export.path
    text = text.replace(
        "# [enriched.options]\n",
        "# Mount the folder in compose.yaml first.\n# [enriched.options]\n",
    )
    note = "# Folders and ports of the containers are not here: see .env and compose.yaml.\n"
    return text.replace("# Full reference:", note + "# Full reference:", 1)
