"""The control socket of the worker: HTTP over a Unix socket, for the web app.

Only programs that may open the file can use it. There is a fixed list of actions with checked
parameters, never a command line, and answers have no names, paths or links.

    GET  /status   what the worker does, the running job and how the last one ended
    GET  /runs     the latest runs
    POST /plan     {"action": "fetch", "kinds": ["photo"], "chats": [1]}: files and seconds
    POST /jobs     the same fields; begins the job
    POST /stop     ends the running job; what is done so far is kept. {"id": 1} ends only that one
    GET  /schedule jobs that begin by themselves, and when they do next
    POST /schedule {"retry": {"every": "week", "on": 1, "time": "03:00"}} replaces them; {} is none
    POST /upload   an archive (application/zip), for the import folder
"""

from __future__ import annotations

import json
import os
import socket
import socketserver
import stat
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Protocol

from vkbackup import upload
from vkbackup.errors import ConfigError, RefusedError
from vkbackup.models import CATEGORIES
from vkbackup.settings_edit import EditError

#: What the site can ask for. No action deletes anything or uses a VK session.
ACTIONS = ("import", "fetch", "retry", "verify", "metadata")
_DOWNLOADS = ("fetch", "retry")
_MAX_BODY = 40_000
_MAX_SETTINGS = 250_000  # the whole file as text
_MAX_CHATS = 2000
_MAX_CLIENTS = 16
#: Seconds to take the rest of a refused upload, so that its client can read the answer.
_DRAIN_S = 30.0
#: The same, but without any data. Such clients must not hold their places for long.
_DRAIN_IDLE_S = 5.0


class Jobs(Protocol):
    def status(self) -> dict[str, Any]: ...
    def runs(self) -> list[dict[str, Any]]: ...
    def submit(self, action: str, kinds: list[str], chats: list[int]) -> None: ...
    def plan(self, action: str, kinds: list[str], chats: list[int]) -> dict[str, int]: ...
    def stop_job(self, number: int | None = None) -> None: ...
    def schedule(self) -> dict[str, Any]: ...
    def set_schedule(self, data: object) -> None: ...
    def settings(self) -> dict[str, Any]: ...
    def set_settings(self, data: object) -> str: ...
    def upload_limit(self) -> int: ...
    def upload(self, body: upload.Body) -> None: ...


def parse_job(body: bytes) -> tuple[str, list[str], list[int]]:
    """The action, the types of files and the chats. ValueError for anything else."""
    data = json.loads(body)  # its errors, also for wrong UTF-8, are ValueErrors
    if not isinstance(data, dict) or data.keys() - {"action", "kinds", "chats"}:
        raise ValueError("unknown fields")
    action, kinds, chats = data.get("action"), data.get("kinds", []), data.get("chats", [])
    if action not in ACTIONS:
        raise ValueError("unknown action")
    if not isinstance(kinds, list) or any(kind not in CATEGORIES for kind in kinds):
        raise ValueError("unknown kinds")
    if "chats" in data and not chats:  # "none" must not become "all"
        raise ValueError("no chats")
    if not isinstance(chats, list) or len(chats) > _MAX_CHATS:
        raise ValueError("unknown chats")
    if any(type(chat) is not int or abs(chat) >= 2**63 for chat in chats):  # True is an int too
        raise ValueError("unknown chats")
    if (kinds or chats) and action not in _DOWNLOADS:
        raise ValueError("a choice is not possible here")
    return action, kinds, chats


def parse_stop(body: bytes) -> int | None:
    """The number of the job to stop, or None for the running one. ValueError for anything else."""
    data = json.loads(body) if body else {}
    if not isinstance(data, dict) or data.keys() - {"id"}:
        raise ValueError("unknown fields")
    if not data:
        return None
    number = data["id"]
    if type(number) is not int:  # True is an int too
        raise ValueError("unknown job")
    return number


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
        elif self.path == "/schedule":
            self._answer(200, self.server.jobs.schedule())
        elif self.path == "/settings":
            try:
                answer = self.server.jobs.settings()
            except RefusedError as exc:
                self._answer(409, {"error": str(exc)})
            else:
                self._answer(200, answer)
        else:
            self._answer(404, {"error": "not_found"})

    def _length(self, digits: int) -> int:
        """-1 if it is wrong or has more digits."""
        length, *more = self.headers.get_all("Content-Length", ["0"])
        valid = not more and length.isascii() and length.isdigit() and len(length) <= digits
        return int(length) if valid else -1

    def _upload(self) -> None:
        size = self._length(15)
        # With a wrong length nobody knows how much comes, but the client may still be sending.
        body = upload.Body(self.rfile, size if size >= 0 else 64 << 10)
        self.connection.settimeout(upload.IDLE_S)
        try:
            if self.headers.get_content_type() != "application/zip":
                self._answer(415, {"error": "not_zip"})
            elif size <= 0:
                self._answer(400, {"error": "bad_request"})
            elif size > self.server.jobs.upload_limit():
                self._answer(413, {"error": "too_large"})
            else:
                self.server.jobs.upload(body)
                self._answer(202, {"ok": True})
        except RefusedError as exc:
            self._answer(409, {"error": str(exc)})
        except upload.CutOffError:
            return
        self.connection.settimeout(_DRAIN_IDLE_S)
        end = time.monotonic() + _DRAIN_S
        with suppress(upload.CutOffError):
            while body.left and time.monotonic() < end:
                body.read()

    def do_POST(self) -> None:
        # Read it before any answer, or the client can get an error instead of the answer.
        # Without a length it would count as empty, also if a damaged line hides the header.
        if "Transfer-Encoding" in self.headers or self.headers.defects:
            self.rfile.read1(64 << 10)
            self._answer(400, {"error": "bad_request"})
            return
        if self.path == "/upload":
            self._upload()
            return
        size = self._length(9)
        limit = _MAX_SETTINGS if self.path == "/settings" else _MAX_BODY
        body = self.rfile.read(min(size, limit + (24 << 10))) if size > 0 else b""
        if self.path not in ("/jobs", "/plan", "/schedule", "/settings", "/stop"):
            self._answer(404, {"error": "not_found"})
            return
        if size < 0 and len(self.headers.get_all("Content-Length", [])) > 1:
            self._answer(400, {"error": "bad_request"})
            return
        if not 0 <= size <= limit:
            self._answer(413, {"error": "too_large"})
            return
        if len(body) < size:
            self._answer(400, {"error": "bad_request"})
            return
        status = 202
        answer: dict[str, Any] = {"ok": True}
        try:
            if self.path == "/stop":
                self.server.jobs.stop_job(parse_stop(body))
            elif self.headers.get_content_type() != "application/json":
                self._answer(415, {"error": "not_json"})
                return
            elif self.path == "/schedule":
                self.server.jobs.set_schedule(json.loads(body))
            elif self.path == "/settings":
                status = 200
                answer["version"] = self.server.jobs.set_settings(json.loads(body))
            elif self.path == "/jobs":
                self.server.jobs.submit(*parse_job(body))
            else:
                action, kinds, chats = parse_job(body)
                if action not in _DOWNLOADS:
                    raise ValueError("only downloads have a plan")
                status, answer = 200, self.server.jobs.plan(action, kinds, chats)
        except (ValueError, TypeError, OverflowError, RecursionError):
            self._answer(400, {"error": "bad_request"})
        except EditError as exc:
            self._answer(422, {"error": exc.code, "detail": exc.detail})
        except RefusedError as exc:
            self._answer(409, {"error": str(exc)})
        else:
            self._answer(status, answer)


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
