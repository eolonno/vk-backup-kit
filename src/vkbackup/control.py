"""The control socket of the worker: HTTP over a Unix socket, for the web app.

Only programs that may open the file can use it. There is a fixed list of actions with checked
parameters, never a command line, and answers have no names, paths or links.

    GET  /status   what the worker does, the running job and how the last one ended
    GET  /runs     the latest runs
    POST /jobs     {"action": "fetch", "kinds": ["photo"]}
    POST /stop     ends the running job; what is done so far is kept
"""

from __future__ import annotations

import json
import os
import socket
import socketserver
import stat
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Protocol

from vkbackup.errors import ConfigError, RefusedError
from vkbackup.models import CATEGORIES

#: What the site can ask for. No action deletes anything or uses a VK session.
ACTIONS = ("import", "fetch", "retry", "verify", "metadata")
_WITH_KINDS = ("fetch", "retry")
_MAX_BODY = 10_000
_MAX_CLIENTS = 16


class Jobs(Protocol):
    def status(self) -> dict[str, Any]: ...
    def runs(self) -> list[dict[str, Any]]: ...
    def submit(self, action: str, kinds: list[str]) -> None: ...
    def stop_job(self) -> None: ...


def parse_job(body: bytes) -> tuple[str, list[str]]:
    """The action and the types of files. ValueError for anything that is not expected."""
    data = json.loads(body)  # its errors, also for wrong UTF-8, are ValueErrors
    if not isinstance(data, dict) or data.keys() - {"action", "kinds"}:
        raise ValueError("unknown fields")
    action, kinds = data.get("action"), data.get("kinds", [])
    if action not in ACTIONS:
        raise ValueError("unknown action")
    if not isinstance(kinds, list) or any(kind not in CATEGORIES for kind in kinds):
        raise ValueError("unknown kinds")
    if kinds and action not in _WITH_KINDS:
        raise ValueError("kinds are not possible here")
    return action, kinds


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    timeout = 10
    server_version, sys_version = "vkbackup", ""

    def log_message(self, *_args: object) -> None:
        """The web app has a log of its own."""

    def send_error(self, code: int, *_args: object) -> None:
        self._answer(code, {"error": "bad_request"})  # instead of a page in HTML

    def _answer(self, status: int, data: dict[str, Any]) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/status":
            self._answer(200, self.server.jobs.status())
        elif self.path == "/runs":
            self._answer(200, {"runs": self.server.jobs.runs()})
        else:
            self._answer(404, {"error": "not_found"})

    def do_POST(self) -> None:
        # Read it before any answer, or the client can get an error instead of the answer.
        length = self.headers.get("Content-Length", "0")
        size = int(length) if length.isascii() and length.isdigit() and len(length) < 10 else -1
        body = self.rfile.read(min(size, 64 << 10)) if size > 0 else b""
        if self.path not in ("/jobs", "/stop"):
            self._answer(404, {"error": "not_found"})
            return
        if not 0 <= size <= _MAX_BODY:
            self._answer(413, {"error": "too_large"})
            return
        if len(body) < size:
            self._answer(400, {"error": "bad_request"})
            return
        try:
            if self.path == "/stop":
                self.server.jobs.stop_job()
            elif self.headers.get_content_type() != "application/json":
                self._answer(415, {"error": "not_json"})
                return
            else:
                self.server.jobs.submit(*parse_job(body))
        except (ValueError, TypeError, RecursionError):
            self._answer(400, {"error": "bad_request"})
        except RefusedError as exc:
            self._answer(409, {"error": str(exc)})
        else:
            self._answer(202, {"ok": True})


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True  # a silent client must not keep the worker from ending
    request_queue_size = 128

    def __init__(self, path: Path, jobs: Jobs) -> None:
        self.jobs = jobs
        self._free = threading.BoundedSemaphore(_MAX_CLIENTS)
        super().__init__(str(path), _Handler)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._free.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:  # no thread was started
            self._free.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._free.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A client that left early is no problem of the worker."""


def _remove_old(path: Path) -> None:
    """After a crash the file is still there, but nobody answers."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(mode):
        raise ConfigError(f"worker.socket: {path} is another file, so it is not replaced")
    with socket.socket(socket.AF_UNIX) as probe:
        probe.settimeout(2)
        try:
            probe.connect(str(path))
        except ConnectionRefusedError:
            path.unlink()
            return
    raise ConfigError(f"worker.socket: another worker uses {path}")


@contextmanager
def serve(path: Path, jobs: Jobs) -> Iterator[None]:
    """Answer requests in the background."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _remove_old(path)
        before = os.umask(0o177)  # only the owner can use it, from the first moment
        try:
            server = _Server(path, jobs)
            mine = path.lstat()
        finally:
            os.umask(before)
    except OSError as exc:
        reason = exc.strerror or exc  # Python itself refuses a path that is too long
        raise ConfigError(f"worker.socket: cannot use {path}: {reason}") from exc
    thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        thread.join()
        with suppress(OSError):  # somebody may have replaced it
            if os.path.samestat(path.lstat(), mine):
                path.unlink()
        server.server_close()
