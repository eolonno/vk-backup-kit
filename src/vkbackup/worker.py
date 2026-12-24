"""`vkbackup worker`: the service next to the web app.

It imports archives that appear in a folder, keeps the published catalog up to date and writes a
small status file. Everything that changes the catalog is one of the normal commands, run as a
separate process: they have a lock, can be stopped and continue where they were.

The worker never makes a request to VK.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

from vkbackup.catalog import Catalog
from vkbackup.config import Config
from vkbackup.errors import ConfigError, VkBackupError
from vkbackup.locking import is_locked
from vkbackup.logs import log_event
from vkbackup.progress import progress_path
from vkbackup.util import now_iso, write_json_atomic

log = logging.getLogger("vkbackup.worker")

STATUS_VERSION = 1
_STATUS_INTERVAL_S = 1.0
_KILL_AFTER_S = 60.0
_RETRY_S = 30.0

Fingerprint = tuple[str, int, int]  # name, size, time of the last change


def _last_run(path: Path) -> tuple[object, ...] | None:
    """What identifies the content of a catalog, or None if it cannot be read."""
    try:
        with closing(Catalog.open_readonly(path)) as catalog:
            runs = catalog.recent_runs(1)
    except VkBackupError:
        return None
    return tuple(runs[0]) if runs else ()


class Worker:
    def __init__(
        self,
        cfg: Config,
        config_path: Path,
        *,
        clock: Callable[[], float] = time.monotonic,
        stop: threading.Event | None = None,
    ) -> None:
        if cfg.worker.import_dir is None:
            raise ConfigError("worker.import_dir: not set (config file or VKBACKUP_IMPORT_DIR)")
        if cfg.publish.path is None:
            raise ConfigError("publish.path: not set, so the web app would not see any import")
        cfg.state.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.cfg = cfg
        self.config_path = config_path
        self.import_dir = cfg.worker.import_dir
        self.clock = clock
        self.stop = stop or threading.Event()
        self._memory = cfg.state.dir / "worker.json"
        self._seen: tuple[Fingerprint, float] | None = None  # the newest archive, and since when
        self._started = False
        self._error = ""
        self._counts: dict[str, int] = {}

    # -- main loop ----------------------------------------------------------------------

    def run(self) -> None:
        log_event(log, "worker_started", "worker started; waiting for archives")
        while not self.stop.is_set():
            try:
                self.tick()
            except (OSError, VkBackupError) as exc:
                self._error = "worker"
                log.error("%s", exc)
                self._write_status("failed")
                self.stop.wait(_RETRY_S)
            self.stop.wait(self.cfg.worker.poll_s)
        log_event(log, "worker_stopped", "worker stopped")

    def tick(self) -> None:
        """One look at everything. Returns when there is nothing left to do."""
        if is_locked(self.cfg.state.dir):  # somebody runs a command by hand
            self._started = False  # it may change or publish the catalog
            self._write_status("busy")
            return
        if not self._started:
            self._prepare()
            self._started = True
        state = self._import()
        if not self.stop.is_set():
            self._write_status(state)

    def _prepare(self) -> None:
        """After a start: get the catalog back, and publish it if the copy is old."""
        catalog, published = self.cfg.state.dir / "catalog.sqlite", self.cfg.publish.path
        wanted = not catalog.exists() and self.cfg.publish.upload and self._has_stored_catalog()
        if wanted and self._run("restore-catalog", state="restoring") and not self.stop.is_set():
            # Importing now would begin a second, empty backup.
            raise VkBackupError("the catalog in the storage could not be restored")
        # File times are no help: opening a catalog is enough to change them.
        if catalog.exists() and published:
            last = _last_run(catalog)
            if last is None or last != _last_run(published):  # None: publishing upgrades it
                self._run("publish", state="publishing")
        self._count()
        self._error = ""

    def _has_stored_catalog(self) -> bool:
        from vkbackup.storage import create_backends

        return create_backends(self.cfg)[0].exists(self.cfg.publish.remote_path)

    # -- importing ----------------------------------------------------------------------

    def _import(self) -> str:
        """Import the newest archive if it is complete and new. Returns the state to show."""
        found = self._newest()
        if found is None:
            self._seen = None
            return "idle" if self._counts else "waiting"
        path, fingerprint = found
        last = self._read_memory()
        if last.get("archive") == list(fingerprint):
            self._error = "" if last.get("ok") else "import"
            return "idle" if last.get("ok") else "failed"
        if self._seen is None or self._seen[0] != fingerprint:
            self._seen = (fingerprint, self.clock())
        if self.clock() - self._seen[1] < self.cfg.worker.settle_s:
            return "copying"
        log_event(log, "import_started", "importing an archive", bytes=fingerprint[1])
        code = self._run("index", state="importing", env={"VKBACKUP_EXPORT": str(path)})
        if self.stop.is_set() or code == 2:  # stopped: begin again after the next start
            return "idle" if self._counts else "waiting"
        self._error = "" if code == 0 else "import"
        write_json_atomic(self._memory, {"archive": fingerprint, "ok": code == 0})
        self._count()
        return "idle" if code == 0 else "failed"

    def _newest(self) -> tuple[Path, Fingerprint] | None:
        archives = []
        try:
            for path in self.import_dir.iterdir():
                if path.suffix.lower() == ".zip" and path.name[0] != "." and path.is_file():
                    info = path.stat()
                    archives.append((info.st_mtime_ns, path, (path.name, info.st_size)))
        except FileNotFoundError:
            return None
        if not archives:
            return None
        changed, path, (name, size) = max(archives)
        return path, (name, size, changed)

    def _read_memory(self) -> dict[str, Any]:
        try:
            data = json.loads(self._memory.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    # -- commands -----------------------------------------------------------------------

    def _command(self, *args: str) -> list[str]:
        return [sys.executable, "-m", "vkbackup", "--config", str(self.config_path), *args]

    def _run(self, *args: str, state: str, env: dict[str, str] | None = None) -> int:
        """Run a command to its end and show its progress. Returns the exit code."""
        started = now_iso()
        self._write_status(state, started_at=started)
        process = subprocess.Popen(
            self._command(*args), env={**os.environ, **(env or {})}, stdin=subprocess.DEVNULL
        )
        stopping: float | None = None
        while True:
            try:
                code = process.wait(_STATUS_INTERVAL_S)
                break
            except subprocess.TimeoutExpired:
                pass
            if not self.stop.is_set():
                self._write_status(state, started_at=started)
            elif stopping is None:
                stopping = time.monotonic()
                process.send_signal(signal.SIGTERM)
            elif time.monotonic() - stopping > _KILL_AFTER_S:
                process.kill()
        if code and not self.stop.is_set():
            log.error("`vkbackup %s` ended with exit code %d", args[0], code)
        return code

    # -- status -------------------------------------------------------------------------

    def _count(self) -> None:
        path = self.cfg.state.dir / "catalog.sqlite"
        if path.exists():
            with closing(Catalog.open_readonly(path)) as catalog:
                totals = catalog.totals()
            self._counts = totals if totals["conversations"] else {}

    def _progress(self) -> dict[str, Any] | None:
        try:
            data = json.loads(progress_path(self.cfg.state.dir).read_text("utf-8"))
            return {key: data[key] for key in ("command", "done", "total")}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write_status(self, state: str, *, started_at: str | None = None) -> None:
        """No names, paths or texts: this file is for other programs."""
        path = self.cfg.worker.status_file
        if path is None:
            return
        working = state not in ("idle", "waiting", "copying", "failed")
        write_json_atomic(
            path,
            {
                "version": STATUS_VERSION,
                "state": state,
                "error": self._error or None,
                "started_at": started_at,
                "updated_at": now_iso(),
                "progress": self._progress() if working else None,
                "counts": self._counts or None,
            },
            mode=0o600,
        )
