"""Exception hierarchy. Each class carries the CLI exit code it maps to."""

from __future__ import annotations


class VkBackupError(Exception):
    """Base class for expected, user-facing failures."""

    exit_code = 1


class ConfigError(VkBackupError):
    """The configuration is invalid; the message names the offending key."""

    exit_code = 3


class ExportError(VkBackupError):
    """The VK export cannot be read or is not what we expect."""


class BadExportError(ExportError):
    """The export is damaged or the wrong one. Trying again with the same file is useless."""

    exit_code = 4


class StorageError(VkBackupError):
    """A storage operation failed or a read-back did not match."""


class EnrichError(VkBackupError):
    """An enriched copy could not be produced or did not verify."""


class SessionError(VkBackupError):
    """Cookies are missing or VK does not consider the session logged in."""


class Interrupted(VkBackupError):
    """The user asked the run to stop; everything done so far is kept."""

    exit_code = 2


class SafetyStop(VkBackupError):
    """VK signalled throttling, a challenge or a login wall: stop and resume later."""

    exit_code = 2


class RefusedError(Exception):
    """A job is not possible now. The text is a code for the web app."""
