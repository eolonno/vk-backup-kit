"""How far the running command is, for other programs.

Commands call ``report``. It writes a small file into the state folder, at most once per second.
Without a target (tests, other uses of the code) it does nothing.
"""

from __future__ import annotations

import time
from contextlib import suppress
from pathlib import Path

from vkbackup.util import write_json_atomic

_INTERVAL_S = 1.0


class _Target:
    path: Path | None = None
    command = ""
    run_id = ""
    written = 0.0


def progress_path(state_dir: Path) -> Path:
    return state_dir / "progress.json"


def start(state_dir: Path, command: str, run_id: str) -> None:
    _Target.path, _Target.command, _Target.run_id = progress_path(state_dir), command, run_id
    _Target.written = 0.0
    report(0, 0)


def report(done: int, total: int) -> None:
    """``total`` is 0 while it is not known. A problem here must not stop the command."""
    now = time.monotonic()
    if _Target.path is None or (_Target.written and now - _Target.written < _INTERVAL_S):
        return
    _Target.written = now
    with suppress(OSError):
        write_json_atomic(
            _Target.path,
            {"command": _Target.command, "run_id": _Target.run_id, "done": done, "total": total},
        )


def finish() -> None:
    if _Target.path is not None:
        with suppress(OSError):
            _Target.path.unlink(missing_ok=True)
        _Target.path = None
