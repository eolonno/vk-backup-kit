"""One command at a time per state folder."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from vkbackup.errors import VkBackupError


class LockedError(VkBackupError):
    """Another command is using the state folder."""


@contextmanager
def state_lock(state_dir: Path, *, wait_s: float = 1.0) -> Iterator[None]:
    """One writer per state directory. Waits a moment, because `is_locked` takes it as well."""
    try:
        import fcntl
    except ImportError:  # not available on Windows
        yield
        return
    with (state_dir / "lock").open("w") as handle:
        deadline = time.monotonic() + wait_s
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise LockedError(f"another vkbackup command is using {state_dir}") from None
            time.sleep(0.05)
        yield


def is_locked(state_dir: Path) -> bool:
    try:
        with state_lock(state_dir, wait_s=0):
            return False
    except LockedError:
        return True
