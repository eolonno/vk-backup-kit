"""The HTTP side of the viewer, on the standard library.

Only GET and HEAD exist. Each connection has a thread, which fits the work: SQLite, files and
rclone pipes all block.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import queue
import re
import socket
import socketserver
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from vkbackup import __version__
from vkbackup.catalog import Catalog, describe
from vkbackup.config import Config
from vkbackup.errors import ConfigError, StorageError, VkBackupError
from vkbackup.storage import create_backends, enriched_name, storage_name
from vkbackup.viewer.login import LoginGuard
from vkbackup.viewer.media import (
    BusyError,
    MediaStore,
    RangeError,
    ThumbCache,
    content_type,
    parse_range,
    render_thumbnail,
)
from vkbackup.viewer.queries import MediaFile, NotFoundError, Queries

log = logging.getLogger("vkbackup.viewer")

_CHUNK = 256 << 10
_STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}
_SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self';"
        " font-src 'self'; media-src 'self'; connect-src 'self'; base-uri 'none';"
        " form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}
_FILE_CSP = "default-src 'none'; sandbox"
_IMMUTABLE = "private, max-age=31536000, immutable"


class BadRequestError(Exception):
    """A parameter is wrong; the message says which."""


def host_allowed(header: str | None, names: frozenset[str]) -> bool:
    """Whether the address in the browser is one of ours.

    Another website can point its own name to this server (DNS rebinding) and would then be
    allowed to read the replies. It cannot do that with an IP address or a name without a dot.
    """
    host = re.sub(r":\d*$", "", header or "").strip("[]").rstrip(".").lower()
    if "." not in host or host.endswith(".localhost") or host in names:
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


class CatalogPool:
    """Read-only connections, reopened when the catalog file is replaced."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._idle: queue.SimpleQueue[tuple[tuple[int, ...], Catalog]] = queue.SimpleQueue()

    def stamp(self) -> tuple[int, ...]:
        """Changes whenever the catalog does."""
        out: list[int] = []
        for path in (self.path, self.path.with_name(f"{self.path.name}-wal")):
            try:
                stat = path.stat()
            except OSError:
                continue
            out += [stat.st_ino, stat.st_mtime_ns, stat.st_size]
        return tuple(out)

    @contextmanager
    def catalog(self) -> Iterator[Catalog]:
        stamp = self.stamp()
        catalog = None
        while catalog is None:
            try:
                known, candidate = self._idle.get_nowait()
            except queue.Empty:
                catalog = Catalog.open_readonly(self.path)
                catalog.db.execute("PRAGMA temp_store = MEMORY")
                break
            if known == stamp:
                catalog = candidate
            else:
                candidate.close()
        try:
            yield catalog
        except BaseException:
            catalog.close()
            raise
        catalog.db.rollback()  # the report queries fill temporary tables
        self._idle.put((stamp, catalog))


class Viewer:
    """Everything the request handlers share."""

    def __init__(self, cfg: Config) -> None:
        viewer = cfg.viewer
        if bool(viewer.basic_auth_user) != bool(viewer.basic_auth_password):
            raise ConfigError(
                "viewer.basic_auth_user: set both the user and the password"
                " (VKBACKUP_VIEWER_PASSWORD), or neither"
            )
        self.tz = cfg.viewer_tz
        self.page_size = viewer.page_size
        self.pool = CatalogPool(cfg.state.dir / "catalog.sqlite")
        with self.pool.catalog() as catalog:  # fail now rather than on the first request
            self.has_text = catalog.has_text
        primary, enriched = create_backends(cfg)
        self.storage_names = storage_name(cfg, primary), enriched_name(cfg, enriched)
        self.media = MediaStore(primary, enriched, viewer.prefer_enriched)
        cache_dir = viewer.cache_dir or cfg.state.dir / "viewer-cache"
        try:
            self.thumbs = ThumbCache(cache_dir, viewer.thumb_cache_mb << 20)
        except OSError as exc:
            raise ConfigError(f"viewer.cache_dir: cannot use {cache_dir}: {exc.strerror}") from exc
        self.rendering = threading.BoundedSemaphore(4)  # each one holds a decoded picture
        self.static = {
            entry.name: entry.read_bytes()
            for entry in resources.files("vkbackup.viewer").joinpath("static").iterdir()
            if Path(entry.name).suffix in _STATIC_TYPES
        }
        self.hosts = frozenset(name.rstrip(".").lower() for name in viewer.allowed_hosts)
        login = f"{viewer.basic_auth_user}:{viewer.basic_auth_password}"
        self.login = LoginGuard(login) if viewer.basic_auth_user else None
        self._cache: dict[str, tuple[tuple[int, ...], float, Any]] = {}
        self._cache_lock = threading.Lock()

    @contextmanager
    def queries(self) -> Iterator[Queries]:
        with self.pool.catalog() as catalog:
            yield Queries(catalog, self.tz)

    def cached(self, name: str, compute: Callable[[Queries], Any]) -> Any:
        """For whole-catalog counts. While `fetch` is running they may be 30 seconds old."""
        with self._cache_lock:
            stamp, now = self.pool.stamp(), time.monotonic()
            entry = self._cache.get(name)
            if entry is None or (entry[0] != stamp and now - entry[1] > 30):
                with self.queries() as q:
                    entry = (stamp, now, compute(q))
                self._cache[name] = entry
            return entry[2]


class Handler(BaseHTTPRequestHandler):
    server: ViewerServer
    protocol_version = "HTTP/1.1"
    server_version = "vkbackup"
    sys_version = ""
    timeout = 60  # also ends transfers to a paused player, which then asks for the rest
    disable_nagle_algorithm = True

    # -- plumbing -----------------------------------------------------------------------

    def log_message(self, format: str, *args: Any) -> None:
        """Requests contain search texts and chat ids, so they are not logged."""

    def do_GET(self) -> None:
        self._started = False
        if "Content-Length" in self.headers or "Transfer-Encoding" in self.headers:
            self.close_connection = True  # a body would be read as the next request
        try:
            self._route()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True  # the browser has left
        except BadRequestError as exc:
            self._problem(HTTPStatus.BAD_REQUEST, str(exc))
        except NotFoundError as exc:
            self._problem(HTTPStatus.NOT_FOUND, str(exc))
        except BusyError:
            self._problem(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "too many transfers at once; try again",
                **{"Retry-After": "10"},
            )
        except StorageError as exc:
            log.warning("cannot read from the storage: %s", exc)
            self._problem(HTTPStatus.BAD_GATEWAY, "the storage cannot deliver this file")
        except VkBackupError as exc:
            log.error("%s", exc)
            self._problem(HTTPStatus.SERVICE_UNAVAILABLE, "the catalog cannot be read")
        except sqlite3.Error as exc:  # without a traceback, which could quote a message
            log.error("cannot read the catalog: %s", describe(exc))
            self._problem(HTTPStatus.SERVICE_UNAVAILABLE, "the catalog cannot be read")
        except Exception:
            log.exception("request failed")
            self._problem(HTTPStatus.INTERNAL_SERVER_ERROR, "internal error, see the log")

    do_HEAD = do_GET

    def _read_only(self) -> None:
        self._started = False
        self.close_connection = True  # a request body may follow; do not read it
        self._problem(HTTPStatus.METHOD_NOT_ALLOWED, "this viewer is read-only", Allow="GET, HEAD")

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _read_only

    def _head(self, status: HTTPStatus, headers: dict[str, str]) -> None:
        self._started = True
        self.send_response(status)
        for name, value in (_SECURITY_HEADERS | headers).items():
            self.send_header(name, value)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()

    def _send(
        self, status: HTTPStatus, body: bytes, kind: str, headers: dict[str, str] | None = None
    ) -> None:
        self._head(
            status, {"Content-Type": kind, "Content-Length": str(len(body))} | (headers or {})
        )
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data: Any, status: HTTPStatus = HTTPStatus.OK, **headers: str) -> None:
        body = json.dumps(data, ensure_ascii=False).encode()
        self._send(
            status, body, "application/json; charset=utf-8", {"Cache-Control": "no-store"} | headers
        )

    def _problem(self, status: HTTPStatus, message: str, **headers: str) -> None:
        if self._started:  # too late for a status; a short body tells the browser
            self.close_connection = True
            return
        self._json({"error": message}, status, **headers)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Errors that the base class finds, such as a malformed request line."""
        self.close_connection = True
        self._started = False
        self._problem(HTTPStatus(code), HTTPStatus(code).phrase)

    def _not_modified(self, etag: str, cache: str) -> bool:
        given = self.headers.get("If-None-Match", "")
        if etag not in (tag.strip().removeprefix("W/") for tag in given.split(",")):
            return False
        self._head(HTTPStatus.NOT_MODIFIED, {"ETag": etag, "Cache-Control": cache})
        return True

    # -- parameters ---------------------------------------------------------------------

    def _param(self, name: str) -> str | None:
        values = self.params.get(name)
        return values[0] if values else None

    def _int(self, name: str) -> int | None:
        value = self._param(name)
        if value is None:
            return None
        if not re.fullmatch(r"-?\d{1,18}", value, re.ASCII):
            raise BadRequestError(f"{name}: must be a number")
        return int(value)

    def _limit(self, default: int) -> int:
        return self._int("limit") or default

    # -- routes -------------------------------------------------------------------------

    def _route(self) -> None:
        self.viewer = self.server.viewer
        try:
            parts = urlsplit(self.path)
        except ValueError:
            raise BadRequestError("malformed address") from None
        self.params = parse_qs(parts.query)
        path = parts.path
        if path == "/healthz":
            with self.viewer.queries() as q:
                q.ping()
            self._json({"status": "ok"})
            return
        # With a login, a foreign name gets nothing: the browser keeps the password per name.
        if self.viewer.login is None and not host_allowed(
            self.headers.get("Host"), self.viewer.hosts
        ):
            self._json(
                {"error": "unknown host name; add it to viewer.allowed_hosts"},
                HTTPStatus.FORBIDDEN,
            )
            return
        login = self.viewer.login
        result = (
            login.check(self.client_address[0], self.headers.get("Authorization"))
            if login
            else "ok"
        )
        if isinstance(result, int):
            self._json(
                {"error": "too many failed logins; try again later"},
                HTTPStatus.TOO_MANY_REQUESTS,
                **{"Retry-After": str(result)},
            )
            return
        if result == "wrong":
            self._json(
                {"error": "login required"},
                HTTPStatus.UNAUTHORIZED,
                **{"WWW-Authenticate": 'Basic realm="vkbackup", charset="UTF-8"'},
            )
            return
        if path == "/":
            self._static("index.html")
            return
        for pattern, action in _ROUTES:
            if match := pattern.fullmatch(path):
                action(self, *match.groups())
                return
        raise NotFoundError("no such page")

    def _static(self, name: str) -> None:
        body = self.viewer.static.get(name)
        if body is None:
            raise NotFoundError("no such page")
        etag = f'"{hashlib.sha256(body).hexdigest()[:32]}"'
        if not self._not_modified(etag, "no-cache"):
            kind = _STATIC_TYPES[Path(name).suffix]
            self._send(HTTPStatus.OK, body, kind, {"ETag": etag, "Cache-Control": "no-cache"})

    def _chats(self) -> None:
        self._json(
            {
                "chats": self.viewer.cached("chats", Queries.chats),
                "has_text": self.viewer.cached("has_text", lambda q: q.catalog.has_text),
                "page_size": self.viewer.page_size,
                "version": __version__,
            }
        )

    def _messages(self, peer: str) -> None:
        position = {n: self._param(n) for n in ("before", "after", "around")}
        day = self._param("date")
        if sum(v is not None for v in (*position.values(), day)) > 1:
            raise BadRequestError("use only one of before, after, around and date")
        try:
            parsed = date.fromisoformat(day) if day else None
        except ValueError:
            raise BadRequestError("date: must look like 2020-01-31") from None
        with self.viewer.queries() as q:
            page = q.messages(int(peer), self._limit(self.viewer.page_size), **position, day=parsed)
        self._json(page)

    def _media_list(self, peer: str) -> None:
        kinds = (self._param("kind") or "photo,video").split(",")
        if not set(kinds) <= {"photo", "video"}:
            raise BadRequestError("kind: must be photo, video or both")
        with self.viewer.queries() as q:
            page = q.media(
                int(peer), self._limit(60), kinds=kinds,
                before=self._int("before"), after=self._int("after"),
            )  # fmt: skip
        self._json(page)

    def _search(self) -> None:
        text = self._param("q") or ""
        if len(text) > 200:
            raise BadRequestError("q: too long")
        with self.viewer.queries() as q:
            found = q.search(
                text, self._limit(30), chat=self._int("chat"), before=self._int("before")
            )
        self._json(found)

    def _stats(self) -> None:
        self._json(self.viewer.cached("stats", Queries.stats))

    def _lookup(self, sha256: str) -> MediaFile:
        with self.viewer.queries() as q:
            return q.file(sha256, *self.viewer.storage_names)

    def _media(self, sha256: str) -> None:
        file = self._lookup(sha256)
        source = self.viewer.media.source(file)
        etag = f'"{source.etag}"'
        if self._not_modified(etag, _IMMUTABLE):
            return
        kind, inline = content_type(file)
        name = f"{sha256[:16]}.{re.sub(r'[^a-z0-9]', '', file.ext)}"
        headers = {
            "Content-Type": kind,
            "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{name}"',
            "Content-Security-Policy": _FILE_CSP,
            "Accept-Ranges": "bytes",
            "Cache-Control": _IMMUTABLE,
            "ETag": etag,
        }
        wanted = self.headers.get("Range")
        if self.headers.get("If-Range", etag) != etag:
            wanted = None
        try:
            part = parse_range(wanted, source.size)
        except RangeError:
            self._json(
                {"error": "range outside the file"},
                HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
                **{"Content-Range": f"bytes */{source.size}"},
            )
            return
        start, length = part or (0, source.size)
        headers["Content-Length"] = str(length)
        status = HTTPStatus.OK
        if part:
            status = HTTPStatus.PARTIAL_CONTENT
            headers["Content-Range"] = f"bytes {start}-{start + length - 1}/{source.size}"
        if self.command == "HEAD" or length == 0:
            self._head(status, headers)
            return
        with source.open(start, length) as stream:
            chunk = stream.read(min(_CHUNK, length))  # before the headers, to report errors
            if not chunk:
                raise StorageError(f"no data for {source.path}")
            self._head(status, headers)
            sent = 0
            while chunk:
                self.wfile.write(chunk)
                sent += len(chunk)
                chunk = stream.read(min(_CHUNK, length - sent)) if sent < length else b""
        if sent != length:
            raise StorageError(f"{source.path} is shorter than expected")

    def _thumb(self, sha256: str) -> None:
        etag = f'"{sha256}-thumb"'
        if self._not_modified(etag, _IMMUTABLE):
            return
        data = self.viewer.thumbs.get(sha256)
        if data is None:
            file = self._lookup(sha256)
            with self.viewer.rendering:
                try:
                    data = render_thumbnail(self.viewer.media.read_original(file))
                except ValueError as exc:
                    raise NotFoundError(f"no thumbnail: {exc}") from exc
            try:
                self.viewer.thumbs.put(sha256, data)
            except OSError as exc:
                log.warning("cannot write to the thumbnail cache: %s", exc.strerror)
        headers = {"ETag": etag, "Cache-Control": _IMMUTABLE}
        self._send(HTTPStatus.OK, data, "image/webp", headers)


_ROUTES: tuple[tuple[re.Pattern[str], Callable[..., None]], ...] = tuple(
    (re.compile(pattern, re.ASCII), action)
    for pattern, action in (
        (r"/static/([a-z-]+\.[a-z0-9]+)", Handler._static),
        (r"/api/chats", Handler._chats),
        (r"/api/chats/(-?\d{1,18})/messages", Handler._messages),
        (r"/api/chats/(-?\d{1,18})/media", Handler._media_list),
        (r"/api/search", Handler._search),
        (r"/api/stats", Handler._stats),
        (r"/media/([0-9a-f]{64})", Handler._media),
        (r"/thumb/([0-9a-f]{64})", Handler._thumb),
    )
)


class ViewerServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, cfg: Config) -> None:
        self.viewer = Viewer(cfg)
        host, port = cfg.viewer.host, cfg.viewer.port
        if ":" in host:
            self.address_family = socket.AF_INET6
        try:
            super().__init__((host, port), Handler)
        except OSError as exc:
            raise VkBackupError(f"cannot listen on {host}:{port}: {exc.strerror}") from exc

    def server_bind(self) -> None:
        # HTTPServer would look up the host name here, which can take seconds.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), self.server_address[1]

    def handle_error(self, request: Any, client_address: Any) -> None:
        log.debug("connection ended early", exc_info=True)

    @property
    def url(self) -> str:
        host = f"[{self.server_name}]" if ":" in self.server_name else self.server_name
        return f"http://{host}:{self.server_port}/"
