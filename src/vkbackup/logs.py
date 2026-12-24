"""Logging: readable console, JSON lines with a run id, and redaction of secrets.

Handlers are attached to the ``vkbackup`` logger only, so chatty libraries (urllib3 logs
request paths at DEBUG) never reach our output. The redaction filter sits on the handlers,
which means that it also covers child loggers used by plugins.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from collections.abc import Iterable
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vkbackup.config import LoggingConfig
from vkbackup.errors import VkBackupError

ROOT = "vkbackup"
_URL_RE = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s\"'<>]+", re.IGNORECASE)
_HEADER_RE = re.compile(r"\b(set-cookie|cookie|authorization)\b(\s*[:=]\s*)[^\r\n]+", re.IGNORECASE)
_PARAM_RE = re.compile(
    r"\b(access_token|token|remix\w*|sign|sig|hash\w*|extra|password|pass|\w*secret\w*|\w*key(?:_id)?)"
    r"(=|\"?\s*:\s*\"?)[^\s&;,\"']+",
    re.IGNORECASE,
)
_secrets: set[str] = set()


def register_secrets(values: Iterable[str]) -> None:
    """Values (such as cookie values) that must never appear in any log."""
    _secrets.update(v for v in values if len(v) >= 6)


def _short_url(match: re.Match[str]) -> str:
    try:
        parts = urlsplit(match[0])
        host = parts.hostname or ""
    except ValueError:
        return "[url]"
    bare = parts.path in ("", "/") and not parts.query
    return f"{parts.scheme}://{host}{'' if bare else '/[redacted]'}"


def redact(text: str) -> str:
    """Reduce URLs to their host and mask cookies, tokens and registered secrets.

    Whole paths are dropped, not only the query: VK puts signatures into paths as well.
    """
    for secret in sorted(_secrets, key=len, reverse=True):
        text = text.replace(secret, "[redacted]")
    text = _URL_RE.sub(_short_url, text)
    text = _HEADER_RE.sub(r"\1\2[redacted]", text)
    return _PARAM_RE.sub(r"\1\2[redacted]", text)


def redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {redact(str(k)): redact_value(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [redact_value(v) for v in value]
    if value is None or isinstance(value, bool | int | float):
        return value
    return redact(str(value))


class RedactionFilter(logging.Filter):
    """Rewrites the record in place, including structured fields and tracebacks."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        if fields := getattr(record, "fields", None):
            record.fields = redact_value(fields)
        if record.exc_info:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


class JsonFormatter(logging.Formatter):
    def __init__(self, run_id: str) -> None:
        super().__init__()
        self.run_id = run_id

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "run_id": self.run_id,
            "event": getattr(record, "event", "log"),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if fields := getattr(record, "fields", None):
            entry["fields"] = fields
        if record.exc_text:
            entry["exception"] = record.exc_text
        return json.dumps(entry, ensure_ascii=False, default=str)


class HumanFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")


def log_event(
    logger: logging.Logger, event: str, message: str, level: int = logging.INFO, **fields: Any
) -> None:
    """Log a message with a machine-readable event name and fields."""
    logger.log(level, message, extra={"event": event, "fields": fields})


class _LogFile(logging.FileHandler):
    """A full disk is reported in one line, and does not change how the command ends."""

    _failed = False

    def handleError(self, record: logging.LogRecord) -> None:
        if not self._failed:
            self._failed = True
            exc = sys.exc_info()[1]
            reason = (exc.strerror if isinstance(exc, OSError) else None) or type(exc).__name__
            if sys.stderr is not None:  # else it would go to stdout
                with suppress(OSError, ValueError):  # the work is more important than the message
                    print(f"vkbackup: cannot write the log file: {reason}", file=sys.stderr)

    def close(self) -> None:
        with suppress(OSError):
            super().close()


def _console_handler(style: str, run_id: str) -> logging.Handler:
    if style == "human" and sys.stderr.isatty():
        try:
            from rich.logging import RichHandler
        except ImportError:
            pass
        else:
            rich_handler: logging.Handler = RichHandler(
                show_path=False, markup=False, highlighter=None
            )
            return rich_handler
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter(run_id) if style == "json" else HumanFormatter())
    return handler


def close_logging() -> None:
    logger = logging.getLogger(ROOT)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


def setup_logging(
    cfg: LoggingConfig, run_id: str, default_json: Path | None = None, *, verbose: bool = False
) -> None:
    """Configure the ``vkbackup`` logger. Safe to call more than once."""
    close_logging()
    logger = logging.getLogger(ROOT)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    level = logging.DEBUG if verbose else getattr(logging, cfg.level.upper())

    console = _console_handler(cfg.console, run_id)
    console.setLevel(level)
    handlers = [console]
    if json_path := cfg.json_file or default_json:
        try:
            json_path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = _LogFile(json_path, encoding="utf-8")
        except OSError as exc:
            raise VkBackupError(f"cannot open the log file {json_path}: {exc.strerror}") from exc
        file_handler.setFormatter(JsonFormatter(run_id))
        file_handler.setLevel(logging.DEBUG)  # the file always has every item
        handlers.append(file_handler)
    for handler in handlers:
        handler.addFilter(RedactionFilter())
        logger.addHandler(handler)
