"""`vkbackup worker`: the service next to the web app.

It imports archives that appear in a folder, keeps the published catalog up to date and writes a
small status file. Everything that changes the catalog is one of the normal commands, run as a
separate process: they have a lock, can be stopped and continue where they were.

Only an archive that is damaged or does not belong here is given up. Every other problem, such as a
storage that is offline, is tried again with growing pauses.

The worker never makes a request to VK.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import signal
import sqlite3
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
from vkbackup.errors import BadExportError, ConfigError, VkBackupError
from vkbackup.locking import is_locked
from vkbackup.logs import log_event
from vkbackup.progress import progress_path
from vkbackup.publish import IMPORT_RUNNING
from vkbackup.storage import create_backends
from vkbackup.util import now_iso, write_json_atomic

log = logging.getLogger("vkbackup.worker")

STATUS_VERSION = 1
_STATUS_INTERVAL_S = 1.0
_KILL_AFTER_S = 60.0
_RETRY_S = 30.0
_RETRY_MAX_S = 3600.0

Fingerprint = tuple[str, int, int]  # hash of the name, size, time of the last change
Outcome = tuple[str, str]  # state and error for the status file


def _last_run(path: Path) -> tuple[object, ...] | None:
    """What identifies the content of a catalog, or None if it cannot be read."""
    try:
        with closing(Catalog.open_readonly(path)) as catalog:
            return catalog.last_run()
    except (VkBackupError, sqlite3.Error):
        return None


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
        self.catalog = cfg.state.dir / "catalog.sqlite"
        self.published = cfg.publish.path
        self.clock = clock
        self.stop = stop or threading.Event()
        self._memory_path = cfg.state.dir / "worker.json"
        self._memory = self._read_memory()
        self._seen: tuple[Fingerprint, float] | None = None  # the newest archive, and since when
        self._checked = False  # whether the catalog and its copy were looked at
        self._pauses: dict[object, tuple[float, int]] = {}  # until when, and failures in a row
        self._counts: dict[str, int] = {}
        self._status_failed = False

    # -- main loop ----------------------------------------------------------------------

    def run(self) -> None:
        log_event(log, "worker_started", "worker started; waiting for archives")
        while not self.stop.is_set():
            try:
                self.tick()
            except Exception as exc:  # a service must outlive any single problem
                log.error("%s: %s", type(exc).__name__, exc)
                self._write_status("failed", "worker")
                self.stop.wait(_RETRY_S)
            self.stop.wait(self.cfg.worker.poll_s)
        log_event(log, "worker_stopped", "worker stopped")

    def tick(self) -> None:
        """One look at everything. Returns when there is nothing left to do."""
        if is_locked(self.cfg.state.dir):  # somebody runs a command by hand
            self._checked = False  # it may change or publish the catalog
            self._write_status("busy")
            return
        state, error = self._work()
        if not self.stop.is_set():
            self._write_status(state, error)

    def _work(self) -> Outcome:
        if not self._checked:
            if not self._restore():  # importing now would begin a second, empty backup
                return "failed", "restore"
            self._count()
            if self._is_outdated():
                self._remember(publish=True)
            self._checked = True
        published = self._publish()
        state, error = self._import()
        if state in ("idle", "waiting") and not (published and self._publish()):
            return "failed", "publish"
        return state, error

    # -- trying again -------------------------------------------------------------------

    def _paused(self, job: object) -> bool:
        return self.clock() < self._pauses.get(job, (0.0, 0))[0]

    def _pause(self, job: object) -> None:
        failures = self._pauses.get(job, (0.0, 0))[1]
        delay = min(_RETRY_S * 2**failures, _RETRY_MAX_S)
        self._pauses[job] = (self.clock() + delay, min(failures + 1, 20))
        log.warning("trying again in %d seconds", delay)

    # -- the catalog and its copies -----------------------------------------------------

    def _restore(self) -> bool:
        """After a lost state, get the catalog back. False if that must be tried again."""
        if self.catalog.exists() or not self.cfg.publish.upload:
            return True
        if self._paused("restore"):
            return False
        try:
            storage = create_backends(self.cfg)[0]
            if storage.stat(self.cfg.publish.remote_path) is None:
                return True
            done = self._run("restore-catalog", state="restoring") == 0
        except VkBackupError as exc:
            log.error("%s", exc)
            done = False
        if not done and not self.stop.is_set():
            self._pause("restore")
        return done

    def _is_outdated(self) -> bool:
        """File times are no help: opening a catalog is enough to change them."""
        if not self.catalog.exists():
            return False
        try:
            with closing(Catalog.open_readonly(self.catalog)) as catalog:
                if catalog.get_meta(IMPORT_RUNNING) or not catalog.totals()["conversations"]:
                    return False
                last = catalog.last_run()
        except (VkBackupError, sqlite3.Error):
            return True  # an older version: publishing upgrades it
        return last != _last_run(self.published)

    def _publish(self) -> bool:
        """Publish if it is necessary. False if that must be tried again."""
        if not self._memory.get("publish"):
            return True
        if self._paused("publish") or self.stop.is_set():
            return False
        if self._run("publish", state="publishing") != 0:
            if not self.stop.is_set():
                self._pause("publish")
            return False
        self._pauses.pop("publish", None)
        self._remember(publish=False)
        self._count()
        return True

    # -- importing ----------------------------------------------------------------------

    def _import(self) -> Outcome:
        """Import the newest archive if it is complete and new."""
        resting = ("idle" if self._counts else "waiting"), ""
        found = self._newest()
        if found is None or self.stop.is_set():
            self._seen = None
            return resting
        path, archive = found
        imported = self._memory.get("imported")
        if imported and archive[2] <= imported[2]:
            if list(archive) != imported and self._seen != (archive, 0.0):
                self._seen = (archive, 0.0)
                log.warning("an archive is older than the one already imported, so it is not used")
            return resting
        if self._memory.get("bad") == list(archive):
            return "failed", "archive"
        if self._seen is None or self._seen[0] != archive:
            self._seen = (archive, self.clock())
        if self.clock() - self._seen[1] < self.cfg.worker.settle_s:
            return "copying", ""
        if self._paused(archive):
            return "failed", "import"

        log_event(log, "import_started", "importing an archive", bytes=archive[1])
        before = _last_run(self.catalog)
        code = self._run("index", state="importing", env={"VKBACKUP_EXPORT": str(path)})
        if self.stop.is_set():  # begin again after the next start
            return resting
        if code == BadExportError.exit_code:
            self._remember(bad=archive)
            return "failed", "archive"
        if code != 0 and not self._import_is_done(before):
            self._pause(archive)
            return "failed", "import"
        self._pauses.clear()
        self._remember(imported=archive, publish=code != 0)
        self._count()
        return "idle", ""

    def _import_is_done(self, before: tuple[object, ...] | None) -> bool:
        """The import may be fine although something after it failed, such as the upload."""
        last = _last_run(self.catalog)
        return last is not None and last != before and last[1:3] == ("index", "done")

    def _newest(self) -> tuple[Path, Fingerprint] | None:
        archives = []
        try:
            for path in self.import_dir.iterdir():
                if path.suffix.lower() == ".zip" and path.name[0] != "." and path.is_file():
                    info = path.stat()
                    archives.append((info.st_mtime_ns, path, info.st_size))
        except FileNotFoundError:
            return None
        if not archives:
            return None
        changed, path, size = max(archives)
        return path, (hashlib.sha256(os.fsencode(path.name)).hexdigest()[:16], size, changed)

    def _read_memory(self) -> dict[str, Any]:
        try:
            data = json.loads(self._memory_path.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _remember(self, **values: Any) -> None:
        for key, value in values.items():
            self._memory[key] = list(value) if isinstance(value, tuple) else value
        write_json_atomic(self._memory_path, self._memory)

    # -- commands -----------------------------------------------------------------------

    def _command(self, *args: str) -> list[str]:
        return [sys.executable, "-m", "vkbackup", "--config", str(self.config_path), *args]

    def _run(self, *args: str, state: str, env: dict[str, str] | None = None) -> int:
        """Run a command to its end and show its progress. Returns the exit code."""
        if self.stop.is_set():
            return 2
        started = now_iso()
        progress = progress_path(self.cfg.state.dir)
        progress.unlink(missing_ok=True)
        self._write_status(state, started_at=started)
        process = subprocess.Popen(
            self._command(*args), env={**os.environ, **(env or {})}, stdin=subprocess.DEVNULL
        )
        stopping: float | None = None
        try:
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
        finally:
            if process.poll() is None:  # never leave a command without its worker
                process.kill()
                process.wait()
            progress.unlink(missing_ok=True)
        if code and not self.stop.is_set():
            log.error("`vkbackup %s` ended with exit code %d", args[0], code)
        return code

    # -- status -------------------------------------------------------------------------

    def _count(self) -> None:
        self._counts = {}
        if not self.catalog.exists():
            return
        try:
            with closing(Catalog.open_readonly(self.catalog)) as catalog:
                totals = catalog.totals()
        except (VkBackupError, sqlite3.Error):
            return
        if totals["conversations"]:
            self._counts = totals

    def _progress(self) -> dict[str, Any] | None:
        try:
            data = json.loads(progress_path(self.cfg.state.dir).read_text("utf-8"))
            return {key: data[key] for key in ("command", "done", "total")}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write_status(self, state: str, error: str = "", *, started_at: str | None = None) -> None:
        """No names, paths or texts: this file is for other programs.

        ``error`` is ``archive`` (needs another file), or ``import``, ``publish``, ``restore`` or
        ``worker``, which are tried again.
        """
        path = self.cfg.worker.status_file
        if path is None:
            return
        working = state not in ("idle", "waiting", "copying", "failed")
        status = {
            "version": STATUS_VERSION,
            "state": state,
            "error": error or None,
            "started_at": started_at,
            "updated_at": now_iso(),
            "progress": self._progress() if working else None,
            "counts": self._counts or None,
        }
        try:
            write_json_atomic(path, status, mode=0o600)
            self._status_failed = False
        except OSError as exc:  # the work itself is more important
            if not self._status_failed:
                log.error("cannot write the status file: %s", exc.strerror)
            self._status_failed = True
