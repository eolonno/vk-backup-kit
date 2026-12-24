"""One command at a time per state folder."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from vkbackup.errors import VkBackupError


class LockedError(VkBackupError):
    """Another command is using the state folder."""


@contextmanager
def state_lock(state_dir: Path) -> Iterator[None]:
    """One writer per state directory."""
    try:
        import fcntl
    except ImportError:  # not available on Windows
        yield
        return
    with (state_dir / "lock").open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise LockedError(f"another vkbackup command is using {state_dir}") from None
        yield


def is_locked(state_dir: Path) -> bool:
    try:
        with state_lock(state_dir):
            return False
    except LockedError:
        return True
