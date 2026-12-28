"""`vkbackup worker`: the service next to the web app.

It imports archives that appear in a folder, keeps the published catalog up to date and writes a
small status file. Everything that changes the catalog is one of the normal commands, run as a
separate process: they have a lock, can be stopped and continue where they were.

Only an archive that is damaged or does not belong here is given up. Every other problem, such as a
storage that is offline, is tried again with growing pauses.

With `worker.socket`, the web app can start and stop jobs, see `control.py`. Only the jobs `fetch`
and `retry` make requests to VK, and never with a VK session. The worker starts none of them by
itself, unless the user sets a schedule, see `schedule.py`.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, closing, nullcontext, suppress
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from vkbackup import __version__, settings_edit, settings_file
from vkbackup.catalog import Catalog
from vkbackup.config import Config, load_config
from vkbackup.errors import BadExportError, ConfigError, RefusedError, VkBackupError
from vkbackup.export import Fingerprint, fingerprint
from vkbackup.indexer import LAST_EXPORT, SECTIONS_VERSION, imported_exports, sections_state
from vkbackup.locking import is_locked
from vkbackup.logs import log_event, redact
from vkbackup.progress import progress_path
from vkbackup.publish import IMPORT_RUNNING, is_uploaded
from vkbackup.report import estimate
from vkbackup.schedule import (
    ACTIONS,
    Rule,
    ScheduleConfig,
    as_tables,
    last_due,
    next_due,
    parse_schedule,
    rules_version,
)
from vkbackup.settings import read_settings
from vkbackup.storage import RcloneBackend, create_backends
from vkbackup.upload import Body, Uploads
from vkbackup.util import StopFlag, now_iso, write_json_atomic

log = logging.getLogger("vkbackup.worker")

STATUS_VERSION = 1
_STATUS_INTERVAL_S = 1.0
_KILL_AFTER_S = 60.0
_RETRY_S = 30.0
_RETRY_MAX_S = 3600.0
_FUTURE_NS = 300 * 10**9  # clocks differ a little
_CHECK_S = 300.0  # a command by hand can begin and die between two looks
_STAT_TIMEOUT_S = 30.0  # `docker stop` must not wait for a server that hangs

_JOB_WAIT_S = 0.5  # how soon a job begins
_SCHEDULE_S = 60.0  # how late a planned job may begin
_CLOCK_S = 86400  # a saved time that is further ahead comes from a wrong clock

Outcome = tuple[str, str]  # state and error for the status file

#: Action -> state for the status file, and the command.
_COMMANDS = {
    "fetch": ("fetching", ("fetch",)),
    "retry": ("fetching", ("fetch", "--retry-failed")),
    "verify": ("verifying", ("verify",)),
    "metadata": ("updating", ("metadata",)),
}
_CHOICE = ("kinds", "chats")
_RESULTS = {0: "done", 1: "errors", 2: "paused"}  # exit codes; every other one is "failed"
_RUN_COMMANDS = ("index", "fetch", "verify", "metadata", "organize")
_RUNS = 50


def _run_result(status: str) -> str:
    """Without the reason, which can hold names and paths."""
    if status.startswith("done with errors") or status.startswith("done, but"):
        return "errors"
    for word in ("done", "paused", "running"):
        if status.startswith(word):
            return word
    return "stopped" if status.startswith("interrupted") else "failed"


def _last_run(path: Path) -> tuple[object, ...] | None:
    """What identifies the content of a catalog, or None if it cannot be read."""
    try:
        with closing(Catalog.open_readonly(path)) as catalog:
            return catalog.last_run()
    except (VkBackupError, sqlite3.Error):
        return None


def _read_fingerprint(note: str | None) -> Fingerprint | None:
    try:
        name, size, changed = json.loads(note or "")
        return str(name), int(size), int(changed)
    except (ValueError, TypeError, OverflowError):
        return None


#: The settings file cannot be replaced at all, unlike with a full disk. EBUSY: it is a mount.
_READ_ONLY = (errno.EROFS, errno.EACCES, errno.EPERM, errno.EBUSY)


def _in_future(archive: Fingerprint) -> bool:
    return archive[2] > time.time_ns() + _FUTURE_NS


class Worker:
    def __init__(
        self,
        cfg: Config,
        config_path: Path,
        *,
        clock: Callable[[], float] = time.monotonic,
        stop: StopFlag | None = None,
    ) -> None:
        self._use(cfg)
        cfg.state.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.config_path = config_path
        self.catalog = cfg.state.dir / "catalog.sqlite"
        self.clock = clock
        self.wall = time.time  # for the schedule
        self.stop = stop or StopFlag()
        self._memory_path = cfg.state.dir / "worker.json"
        self._memory = self._read_memory()
        self._seen: tuple[Fingerprint, float] | None = None  # the newest archive, and since when
        self._checked = False  # whether the catalog and its copy were looked at
        self._checked_at = 0.0
        self._pauses: dict[object, tuple[float, int]] = {}  # until when, and failures in a row
        self._counts: dict[str, int] = {}
        self._imported: Fingerprint | None = None  # as the catalog says
        self._used: set[Fingerprint] = set()  # all that were imported
        self._ignored: set[Fingerprint] = set()  # too old, and reported
        self._exists = self._unreadable = self._unfinished = False
        self._status_failed = False
        self._status: dict[str, Any] = {"state": "starting", "error": None}
        self._lock = threading.RLock()  # for the jobs, which come from another thread
        self._memory_lock = threading.Lock()  # apart, because a slow disk must not block a stop
        self._job: dict[str, Any] | None = None
        self._last_job: dict[str, Any] | None = None
        #: Goes on after a restart, so that an old page cannot stop a new job by its number.
        self._job_number = int(time.time())
        last = self._memory.get("job")
        if type(last) is int and last < 2**52:  # JavaScript is exact up to 2**53
            self._job_number = max(self._job_number, last)
        self._job_begun = False
        self._planning = threading.Lock()
        self._schedule_changed = False
        self._moved = False  # whether older rules were looked at
        self._uploads = Uploads()
        self._stop_job = threading.Event()  # only while a job runs, so it stops nothing else
        self._imports = 0
        #: Archives that were there when the user stopped an import, by name, and since when.
        self._held: dict[str, tuple[Fingerprint, float]] = {}
        self._holds = False  # one of them is still there

    def _use(self, cfg: Config) -> None:
        if cfg.worker.import_dir is None:
            raise ConfigError("worker.import_dir: not set (config file or VKBACKUP_IMPORT_DIR)")
        if cfg.publish.path is None:
            raise ConfigError("publish.path: not set, so the web app would not see any import")
        self.cfg, self.import_dir, self.published = cfg, cfg.worker.import_dir, cfg.publish.path

    def _reload(self) -> None:
        """The commands read the settings each time, so the worker must not use older ones."""
        with self._memory_lock:  # `set_schedule` changes the file from another thread
            cfg = load_config(self.config_path)
            if cfg == self.cfg:
                return
            if cfg.state.dir != self.cfg.state.dir:
                raise ConfigError("state.dir: changed; restart the worker to use it")
            if cfg.worker.socket != self.cfg.worker.socket:
                raise ConfigError("worker.socket: changed; restart the worker to use it")
            self._use(cfg)
        self._moved = self._checked = False
        self._pauses.clear()
        log.info("the settings have changed")

    # -- main loop ----------------------------------------------------------------------

    def run(self) -> None:
        with self._control():
            self._uploads.clean(self.import_dir)
            log_event(log, "worker_started", "worker started; waiting for archives")
            while not self.stop.is_set():
                try:
                    self.tick()
                except Exception as exc:  # a service must outlive any single problem
                    log.error("%s: %s", type(exc).__name__, exc)
                    self._end_job("failed")
                    self._write_status("failed", "worker")
                    self._rest(_RETRY_S)
                self._rest(self._pause_between_looks())
        self._uploads.close()
        log_event(log, "worker_stopped", "worker stopped")

    def _control(self) -> AbstractContextManager[None]:
        path = self.cfg.worker.socket
        if path is None:
            return nullcontext()
        if not hasattr(socket, "AF_UNIX"):
            raise ConfigError("worker.socket: not possible on this system")
        from vkbackup.control import serve

        return serve(path, self)

    def _rest(self, seconds: float) -> None:
        """Wait, but not if there is a new job or a stop."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            new = self._schedule_changed or (self._job and not self._job_begun)
            if new or self._stop_job.is_set() or self.stop.wait(min(left, _JOB_WAIT_S)):
                return

    def tick(self) -> None:
        """One look at everything. Returns when there is nothing left to do."""
        self._schedule_changed = False
        self._reload()
        self._move_rules()
        self._note_rules()
        if is_locked(self.cfg.state.dir):  # somebody runs a command by hand
            self._checked = False  # it may change or publish the catalog
            self._write_status("busy")
            if self._stop_job.is_set():  # an import that waited for its archive
                self._end_job("stopped")
            return
        self._start_planned()
        if (job := self._begin_job()) and not self._do_job(job):
            self._write_status("copying")
            return
        state, error = self._work()
        if not self.stop.is_set():
            self._write_status(state, error)

    def _work(self) -> Outcome:
        if self._unreadable or (self._exists and not self.catalog.exists()):
            self._checked = False
        if self._exists and self.clock() - self._checked_at >= _CHECK_S:
            self._checked = False
        if not self._checked:
            if not self._restore():  # importing now would begin a second, empty backup
                return "failed", "restore"
            self._look()
            if not self._exists:
                self._remember(bad=None)  # it may be right for a new catalog
            if self._is_outdated():
                self._remember(publish=True)
            self._checked, self._checked_at = True, self.clock()
        published = self._publish()
        if self._unreadable:
            return "failed", "publish"  # nothing may be added to a damaged catalog
        state, error = self._import()
        if state in ("idle", "waiting") and not (published and self._publish()):
            return "failed", "publish"
        return state, error

    # -- jobs from the web app ----------------------------------------------------------

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                **self._status,
                "version": __version__,
                "job": self._job and {key: self._job[key] for key in ("id", "action")},
                "last_job": self._last_job,
                "imports": self._imports,  # since the start, also those without a job
            }

    def runs(self) -> list[dict[str, Any]]:
        try:
            with closing(Catalog.open_readonly(self.catalog)) as catalog:
                return [
                    {
                        "command": run["command"] if run["command"] in _RUN_COMMANDS else "other",
                        "started_at": run["started_at"],
                        "finished_at": run["finished_at"],
                        "result": _run_result(run["status"]),
                    }
                    for run in catalog.recent_runs(_RUNS)
                ]
        except (VkBackupError, sqlite3.Error):
            return []

    def _require_catalog(self) -> None:
        if not self.catalog.exists():
            raise RefusedError("no_catalog")
        if self._unfinished:  # the results of a job could not be published
            raise RefusedError("import_unfinished")

    def plan(self, action: str, kinds: list[str], chats: list[int]) -> dict[str, int]:
        """How many files a download would ask for, and about how long it takes. Asks nobody."""
        self._require_catalog()
        cfg = self.cfg
        with self._planning:  # one at a time, to leave the processor to the commands
            try:
                with closing(Catalog.open_readonly(self.catalog)) as catalog:
                    if catalog.get_meta(IMPORT_RUNNING) is not None:  # newer than `_unfinished`
                        raise RefusedError("import_unfinished")
                    return estimate(cfg, catalog, action == "retry", kinds, chats)
            except RefusedError:
                raise
            except Exception as exc:  # a damaged or older catalog, or a plugin
                log.warning("cannot plan a download: %s", type(exc).__name__)
                raise RefusedError("plan_failed") from None

    def submit(self, action: str, kinds: list[str], chats: list[int]) -> None:
        with self._lock:
            if self._job or is_locked(self.cfg.state.dir):
                raise RefusedError("busy")
            if action != "import":
                self._require_catalog()
            self._job_number += 1
            number = self._job_number
            self._job = {"id": number, "action": action, "kinds": kinds, "chats": chats}
        with suppress(OSError):  # a full disk; the time is nearly always enough
            self._remember(job=number)

    def stop_job(self, number: int | None = None) -> None:
        """Stop the running job, or only the one with this number."""
        there = {}
        with suppress(OSError):  # a stop must work without the folder too
            there = {archive[0]: (archive, self.clock()) for _path, archive in self._archives()}
        with self._lock:
            if not self._job or number not in (None, self._job["id"]):
                raise RefusedError("no_job")
            if self._job["action"] == "import":
                self._held.update(there)  # or it would begin again at once
            if self._job_begun:
                self._stop_job.set()
            else:
                self._end_job("stopped")

    # -- jobs at planned times ----------------------------------------------------------

    # The rules are in the settings file. Older versions had them in the state folder, where they
    # stay if the file is read-only, as in an image. `schedule` in the memory has the rules that the
    # saved times belong to, and `schedule_in_file` says that the file counts, even if it has none.

    def _rules(self) -> dict[str, Rule]:
        rules = self.cfg.schedule.rules()
        return rules if rules or self._memory.get("schedule_in_file") else self._known_rules()

    def _known_rules(self) -> dict[str, Rule]:
        try:
            return parse_schedule(self._memory.get("schedule", {}))
        except ValueError:
            return {}  # better no job than one at a wrong time

    def _move_rules(self) -> None:
        """Bring rules of an older version into the settings file, once."""
        if self._moved or self._memory.get("schedule_in_file"):
            return
        self._moved = True
        with self._memory_lock:
            try:
                if not self.cfg.schedule.rules():
                    if not (known := self._known_rules()):
                        return
                    self._write_rules(known)
                    self.cfg = replace(self.cfg, schedule=ScheduleConfig(**known))
                self._save_schedule(schedule_in_file=True)
            except (OSError, ConfigError, RefusedError) as exc:
                log.info("the schedule stays in the state folder: %s", type(exc).__name__)

    def _write_rules(self, rules: dict[str, Rule]) -> Callable[[], object]:
        """Returns what brings the file back as it was."""
        path = self.config_path
        text, version = settings_file.read(path)
        new = settings_file.with_schedule(text, as_tables(rules))
        after = settings_file.save(path, new, version)
        return lambda: settings_file.save(path, text, after, keep=False)

    def _note_rules(self) -> None:
        with self._memory_lock:
            try:
                self._save_rules()
            except OSError as exc:  # nothing is started before it works
                log.warning("cannot save the schedule: %s", type(exc).__name__)

    def _save_rules(self) -> None:
        """A rule that was edited by hand must not run for a time before that. Needs the lock."""
        rules, known = self._rules(), self._known_rules()
        # Without this, a copy of rules in the file would later pass for those of an older
        # version, and come back after the user has deleted them.
        in_file = bool(self.cfg.schedule.rules() or self._memory.get("schedule_in_file"))
        if rules == known and in_file == bool(self._memory.get("schedule_in_file")):
            return
        now, times = int(self.wall()), self._saved_times("planned")
        kept = [action for action, rule in rules.items() if known.get(action) == rule]
        lowered = self._saved_times("lowered")
        self._save_schedule(
            schedule={action: asdict(rule) for action, rule in rules.items()},
            planned={a: times.get(a, now) if a in kept else now for a in rules},
            lowered={a: at for a, at in lowered.items() if a in kept},
            schedule_in_file=in_file,
        )

    def _saved_times(self, key: str) -> dict[str, int]:
        """`planned`: until when the planned times of each job are done with.

        `lowered`: used instead of those that are far ahead. Either this clock is wrong or the one
        before was, so both are kept until that is known.
        """
        saved = self._memory.get(key)
        if not isinstance(saved, dict):
            return {}
        return {action: at for action, at in saved.items() if type(at) is int}

    def _save_schedule(self, **values: Any) -> None:
        """Unlike `_remember`, nothing changes if it cannot be saved. Needs `_memory_lock`."""
        write_json_atomic(self._memory_path, {**self._memory, **values})
        self._memory.update(values)

    def schedule(self) -> dict[str, Any]:
        cfg, now, rules = self.cfg, self.wall(), self._rules()
        due = {action: next_due(rule, now, cfg.viewer_tz) for action, rule in rules.items()}
        return {
            "schedule": {action: asdict(rule) for action, rule in rules.items()},
            "next": {
                action: datetime.fromtimestamp(at, cfg.viewer_tz).isoformat()
                for action, at in due.items()
            },
            "timezone": cfg.viewer.timezone or cfg.export.timezone,
            "version": rules_version(rules),
        }

    def set_schedule(self, data: object) -> None:
        """Replace all rules. ValueError if they are wrong.

        With `{"schedule": rules, "version": ...}` only if the present ones have this version.
        """
        version = None
        if isinstance(data, dict) and "version" in data:
            if data.keys() != {"schedule", "version"} or not isinstance(data["version"], str):
                raise ValueError("unknown fields")
            data, version = data["schedule"], data["version"]
        rules = parse_schedule(data)
        with self._memory_lock:
            try:  # it may have been edited since the last look
                fresh = load_config(self.config_path).schedule
            except ConfigError:
                raise RefusedError("bad_settings") from None
            self.cfg = replace(self.cfg, schedule=fresh)
            before, used = self._rules(), self._saved_times("planned")
            if version not in (None, rules_version(before)):
                raise RefusedError("changed")
            if fresh.rules() and not self._memory.get("schedule_in_file"):
                try:  # before the file changes, or older rules could come back after a crash
                    self._save_schedule(schedule_in_file=True)
                except OSError:
                    raise RefusedError("not_saved") from None
            now = int(self.wall())  # a new rule must not run for a time before it was set
            kept = {
                action: used.get(action, now) if rule == before.get(action) else now
                for action, rule in rules.items()
            }
            lowered = {
                action: at
                for action, at in self._saved_times("lowered").items()
                if action in rules and rules[action] == before.get(action)
            }
            saved = {action: asdict(rule) for action, rule in rules.items()}
            # The file first: after a crash in between, it counts, and `_note_rules` does the rest.
            undo: Callable[[], object] | None = None
            try:
                undo = self._write_rules(rules)
            except ConfigError:
                raise RefusedError("bad_settings") from None
            except OSError as exc:
                if exc.errno not in _READ_ONLY:
                    raise RefusedError("not_saved") from None
                if fresh.rules():
                    raise RefusedError("read_only") from None
            try:
                self._save_schedule(
                    schedule=saved, planned=kept, lowered=lowered, schedule_in_file=undo is not None
                )
            except OSError:
                if undo:
                    with suppress(OSError, ConfigError, RefusedError):
                        undo()
                raise RefusedError("not_saved") from None
            if undo:
                self.cfg = replace(self.cfg, schedule=ScheduleConfig(**rules))
        self._schedule_changed = True
        log_event(log, "schedule_changed", f"schedule changed: {', '.join(rules) or 'empty'}")

    # -- settings from the web app ------------------------------------------------------

    def settings(self) -> dict[str, Any]:
        """All settings with their sources, and the file without passwords."""
        path = self.config_path
        try:
            text, version = settings_file.read(path)
            found = read_settings(path)
            if settings_file.read(path)[1] != version:
                raise RefusedError("changed")  # just now; the next request gets it
            masked = settings_edit.mask(text)
            writable = settings_file.is_writable(path)
        except (ConfigError, OSError, ValueError, OverflowError, RecursionError):
            raise RefusedError("bad_settings") from None
        return {
            "settings": [{**asdict(s), "editable": s.key in settings_edit.EDITABLE} for s in found],
            "text": masked and masked.text,
            "version": version,
            "writable": writable,
        }

    def set_settings(self, data: object) -> str:
        """Save single `values` or the whole `text`. Returns the new version of the file.

        ValueError for a wrong request, EditError for settings that are wrong or protected.
        """
        if not isinstance(data, dict) or not isinstance(expected := data.get("version"), str):
            raise ValueError("no version")
        if data.keys() not in ({"version", "values"}, {"version", "text"}):
            raise ValueError("unknown fields")
        if not isinstance(data.get("text", ""), str):
            raise ValueError("unknown text")
        with self._memory_lock:
            try:
                old, version = settings_file.read(self.config_path)
                if version != expected:
                    raise RefusedError("changed")
                before = load_config(self.config_path).schedule
                if "text" in data:
                    new = settings_edit.with_text(old, data["text"])
                else:
                    new = self._with_values(old, data["values"])
            except (ConfigError, OSError):
                raise RefusedError("bad_settings") from None
            try:
                if before.rules() and not self._memory.get("schedule_in_file"):
                    self._save_schedule(schedule_in_file=True)  # as in `set_schedule`
                after = settings_file.save(self.config_path, new, version)
            except ConfigError as exc:
                raise settings_edit.EditError("invalid", redact(str(exc))) from None
            except OSError as exc:
                code = "read_only" if exc.errno in _READ_ONLY else "not_saved"
                raise RefusedError(code) from None
            try:  # now, or a rule that was just removed could still start
                fresh = load_config(self.config_path).schedule
                self.cfg = replace(self.cfg, schedule=fresh)
                self._save_rules()
            except ConfigError:  # edited by hand in this moment; the next look tells it
                pass
            except OSError:
                try:
                    settings_file.save(self.config_path, old, after, keep=False)
                    self.cfg = replace(self.cfg, schedule=before)
                except (OSError, ConfigError, RefusedError) as exc:
                    log.warning(
                        "the settings could not be put back, so the new ones count: %s",
                        type(exc).__name__,
                    )
                raise RefusedError("not_saved") from None
        self._schedule_changed = True  # look at the file now
        log_event(log, "settings_saved", "the settings were changed through the socket")
        return after

    def _with_values(self, text: str, values: object) -> str:
        new = settings_edit.with_values(text, values)
        locked = {s.key for s in read_settings(self.config_path) if s.variable}
        if isinstance(values, dict) and (keys := sorted(locked & values.keys())):
            raise settings_edit.EditError("locked", keys[0])
        return new

    def _pause_between_looks(self) -> float:
        poll = self.cfg.worker.poll_s
        return min(poll, _SCHEDULE_S) if self.cfg.worker.socket and self._rules() else poll

    def _start_planned(self) -> None:
        """Begin the job whose time has come. Several missed times count as one."""
        if self.cfg.worker.socket is None:  # then nobody could turn it off either
            return
        # Not before a look at the catalog, which finds out whether an import was cut off.
        ready = self._checked and self._exists and not self._unfinished and not self._unreadable
        if self._job or not ready or self._paused("schedule"):
            return
        with self._memory_lock:
            action = self._take_planned()
        if action:
            with suppress(RefusedError):  # the user was faster; the next time comes
                self.submit(action, [], [])

    def _take_planned(self) -> str | None:
        """The time is used up before the job begins, or a crash would repeat it for ever."""
        rules, now = self._rules(), self.wall()
        used, before = self._saved_times("planned"), self._saved_times("lowered")
        if rules != self._known_rules():
            return None
        times, lowered = {}, {}
        for action in rules:
            at = used.get(action)
            if at is None:
                times[action] = int(now)
            elif at > now + _CLOCK_S:
                low = before.get(action, int(now))
                times[action] = lowered[action] = low if low <= now + _CLOCK_S else int(now)
            else:
                times[action] = at
        due = {action: last_due(rule, now, self.cfg.viewer_tz) for action, rule in rules.items()}
        ready = [action for action in ACTIONS if action in rules and due[action] > times[action]]
        first = min(ready, key=due.__getitem__, default=None)
        if first:
            times[first] = int(due[first])
            lowered.pop(first, None)
        planned = {a: used[a] if a in lowered else at for a, at in times.items()}
        if planned != used or lowered != before:
            try:
                self._save_schedule(planned=planned, lowered=lowered)
            except OSError as exc:
                log.warning("cannot save the time of a planned job: %s", type(exc).__name__)
                self._pause("schedule")
                return None
            self._pauses.pop("schedule", None)
        return first

    def upload_limit(self) -> int:
        return self.cfg.worker.max_upload_mb * 1_000_000

    def upload(self, body: Body) -> None:
        """Put an archive into the import folder. It is imported like any other."""
        size = body.left
        self._uploads.receive(self.import_dir, body)
        log_event(log, "archive_uploaded", "an archive was uploaded", bytes=size)

    def _begin_job(self) -> dict[str, Any] | None:
        with self._lock:
            job = self._job
            begins = job is not None and not self._job_begun
            if job and begins:
                self._job_begun = True
                job["imports"] = self._imports
                log_event(log, "job_started", f"job started: {job['action']}")
                if job["action"] == "import":  # also what was stopped or given up
                    self._held = {}
                    self._pauses.clear()
                    self._checked = False
        if job and begins and job["action"] == "import":
            self._remember(bad=None)
        return job

    def _stopping(self) -> bool:
        return self.stop.is_set() or self._stop_job.is_set()

    def _do_job(self, job: dict[str, Any]) -> bool:
        """False if it must go on at the next look."""
        action = job["action"]
        if action == "import":
            state, error = self._work()
            if self._imports > job["imports"]:
                result = "done"
            elif state == "copying" and not self._stopping():
                return False
            else:
                result = "failed" if error else "nothing"
        else:
            state, command = _COMMANDS[action]
            choice = [f"--{key}={','.join(map(str, job[key]))}" for key in _CHOICE if job[key]]
            code = self._run(*command, *choice, state=state)
            result = _RESULTS.get(code, "failed")
            self._checked = False  # the catalog has changed
        self._end_job(result)
        return True

    def _end_job(self, result: str) -> None:
        with self._lock:
            if not self._job:
                return
            if result != "done" and self._stopping():
                result = "stopped"
            job, self._job, self._job_begun = self._job, None, False
            self._stop_job.clear()
            self._last_job = {
                "id": job["id"],
                "action": job["action"],
                "result": result,
                "finished_at": now_iso(),
            }
        log_event(log, "job_ended", f"job ended: {job['action']}: {result}", result=result)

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
            self._write_status("restoring")
            storage = create_backends(self.cfg)[0]
            if isinstance(storage, RcloneBackend):
                storage.stat_timeout_s = _STAT_TIMEOUT_S
            if storage.stat(self.cfg.publish.remote_path) is None:
                return True
            done = self._run("restore-catalog", state="restoring") == 0
        except VkBackupError as exc:
            log.error("%s", exc)
            done = False
        if not done and not self._stopping():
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
                if self.cfg.publish.upload and not is_uploaded(self.cfg, catalog):
                    return True
        except (VkBackupError, sqlite3.Error):
            # An older version, which publishing upgrades. A damaged one is refused there.
            return True
        return last != _last_run(self.published)

    def _publish(self) -> bool:
        """Publish if it is necessary. False if that must be tried again."""
        if not self._memory.get("publish"):
            return True
        if self._paused("publish") or self._stopping():
            return False
        code = self._run("publish", state="publishing")
        self._look()  # publishing also upgrades an older catalog
        if code != 0:
            if not self._stopping():
                self._pause("publish")
            return False
        if self._is_outdated():  # such as a command by hand that began and died in between
            log.warning("a copy of the catalog is not up to date after publishing")
            self._pause("publish")
            return False
        self._pauses.pop("publish", None)
        self._remember(publish=False)
        return True

    # -- importing ----------------------------------------------------------------------

    def _import(self) -> Outcome:
        """Import the newest archive if it is complete and new."""
        resting = ("idle" if self._counts else "waiting"), ""
        if self._unfinished and self._counts:
            resting = "failed", "import"  # it was cut off, and its archive is gone
        found = self._newest()
        if found is None or self._stopping():
            self._seen = None
            return ("failed", "stopped") if self._holds else resting
        path, archive = found
        if archive in self._bad():
            return "failed", "archive"
        if self._seen is None or self._seen[0] != archive:
            self._seen = (archive, self.clock())
        if self.clock() - self._seen[1] < self.cfg.worker.settle_s:
            return "copying", ""
        if self._paused(archive):
            return "failed", "import"

        log_event(log, "import_started", "importing an archive", bytes=archive[1])
        code = self._run("index", state="importing", env={"VKBACKUP_EXPORT": str(path)})
        if self.stop.is_set():  # begin again after the next start
            return resting
        self._look()
        done = self._imported == archive and not self._incomplete
        if self._stop_job.is_set() and not done:
            return resting
        if code == BadExportError.exit_code:
            self._checked = False  # some chats may be new, and not stored yet
            self._remember(bad=[*self._bad(), archive])
            return "failed", "archive"
        # It may be fine although something after it failed, such as the upload.
        if code != 0 and not done:
            self._pause(archive)
            return "failed", "import"
        self._imports += 1
        self._pauses.clear()
        self._remember(publish=code != 0)
        return "idle", ""

    def _is_new(self, archive: Fingerprint) -> bool:
        if archive in self._used:
            return self._incomplete and archive == self._imported
        # Without those from the future, because every other one would look old.
        dates = [used[2] for used in self._used if not _in_future(used)]
        if not dates or archive[2] > max(dates):
            return True
        if archive not in self._ignored:
            self._ignored.add(archive)
            log.warning("an archive is older than the one already imported, so it is not used")
        return False

    def _archives(self) -> list[tuple[Path, Fingerprint]]:
        archives = []
        try:
            paths = list(self.import_dir.iterdir())
        except FileNotFoundError:
            return []
        for path in paths:
            with suppress(FileNotFoundError):  # it was just removed or renamed
                if path.suffix.lower() == ".zip" and path.name[0] != "." and path.is_file():
                    archives.append((path, fingerprint(path)))
        return archives

    def _is_held(self, archive: Fingerprint) -> bool:
        """Whether the user stopped its import. Another file with the same name is a new one."""
        held = self._held.get(archive[0])
        if held is None:
            return False
        if held[0] != archive:
            if self.clock() - held[1] > self.cfg.worker.settle_s + self.cfg.worker.poll_s:
                return False
            self._held[archive[0]] = (archive, self.clock())  # it was still being copied
        return True

    def _newest(self) -> tuple[Path, Fingerprint] | None:
        """The newest archive that was not imported yet, or a bad one if there is no other.

        Those with a wrong date come last and all of them are imported, so the oldest is first.
        """
        bad = self._bad()
        archives = []
        self._holds = False
        for path, archive in self._archives():
            if not self._is_new(archive):
                continue
            if self._is_held(archive):
                self._holds = True
                continue
            ahead = _in_future(archive)
            order = -archive[2] if ahead else archive[2]
            archives.append((archive not in bad, not ahead, order, path, archive))
        if not archives:
            return None
        *_order, path, archive = max(archives)
        return path, archive

    def _bad(self) -> list[Fingerprint]:
        """Archives that cannot be read, so trying again is useless."""
        items = self._memory.get("bad")
        if not isinstance(items, list):
            return []
        return [tuple(item) for item in items if isinstance(item, list | tuple)]

    def _read_memory(self) -> dict[str, Any]:
        try:
            data = json.loads(self._memory_path.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _remember(self, **values: Any) -> None:
        with self._memory_lock:  # new jobs come from another thread
            if "job" in values:
                values["job"] = self._job_number  # the next job may have been faster
            self._memory.update(values)
            write_json_atomic(self._memory_path, self._memory)

    # -- commands -----------------------------------------------------------------------

    def _command(self, *args: str) -> list[str]:
        return [sys.executable, "-m", "vkbackup", "--config", str(self.config_path), *args]

    def _run(self, *args: str, state: str, env: dict[str, str] | None = None) -> int:
        """Run a command to its end and show its progress. Returns the exit code."""
        if self._stopping():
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
                if not self._stopping():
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
        if code and not self._stopping():
            log.error("`vkbackup %s` ended with exit code %d", args[0], code)
        return code

    # -- status -------------------------------------------------------------------------

    def _look(self) -> None:
        """What the catalog has, and which archive it comes from."""
        self._counts, self._imported, self._used = {}, None, set()
        self._unreadable = self._unfinished = self._incomplete = False
        self._exists = self.catalog.exists()
        if not self._exists:
            return
        try:
            with closing(Catalog.open_readonly(self.catalog)) as catalog:
                totals = catalog.totals()
                note, used = catalog.get_meta(LAST_EXPORT), imported_exports(catalog)
                self._unfinished = catalog.get_meta(IMPORT_RUNNING) is not None
                # Its last import was by a version that read less from an archive.
                self._incomplete = sections_state(catalog)[0] < SECTIONS_VERSION
        except (VkBackupError, sqlite3.Error):
            self._unreadable = True
            return
        if totals["conversations"]:
            self._counts = totals
            if not self._unfinished:  # else any archive is welcome, also one from before
                self._imported = _read_fingerprint(note)
                if self._imported:
                    self._used = {self._imported, *used}

    def _progress(self) -> dict[str, Any] | None:
        try:
            data = json.loads(progress_path(self.cfg.state.dir).read_text("utf-8"))
            return {key: data[key] for key in ("command", "done", "total")}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _write_status(self, state: str, error: str = "", *, started_at: str | None = None) -> None:
        """No names, paths or texts: this file is for other programs.

        ``error`` is ``archive`` (needs another file), ``stopped`` (waits for an import job), or
        ``import``, ``publish``, ``restore`` or ``worker``, which are tried again.
        """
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
        with self._lock:
            self._status = status
        path = self.cfg.worker.status_file
        if path is None:
            return
        try:
            write_json_atomic(path, status, mode=0o600)
            self._status_failed = False
        except OSError as exc:  # the work itself is more important
            if not self._status_failed:
                log.error("cannot write the status file: %s", exc.strerror)
            self._status_failed = True
