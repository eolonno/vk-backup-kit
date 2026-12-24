"""Any rclone remote: WebDAV, S3, SFTP, Google Drive and so on.

Uses the rclone command line. Two rules come from experience with small servers:
``rcat`` always gets ``--size`` (without it rclone may spool the whole stream to a
temporary directory first), and large files are transferred one at a time.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import IO, Any, Self

from vkbackup.errors import ConfigError, StorageError
from vkbackup.logs import redact
from vkbackup.storage.base import FileStat, Options, StorageBackend, check_rel
from vkbackup.util import CHUNK

_NOT_FOUND = (3, 4)  # rclone exit codes: directory / file not found
_BATCH_LIMIT = 32 << 20  # larger files are uploaded one at a time
_HASH_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")


class _Watched(io.RawIOBase):
    """Output of a process that is killed when it keeps a reader waiting for too long.

    Time in which nobody reads does not count.
    """

    def __init__(self, process: subprocess.Popen[bytes], timeout: float) -> None:
        self._process = process
        self._timeout = timeout
        self._waiting_since: float | None = None
        self._late = False
        self._done = threading.Event()
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self) -> None:
        while not self._done.wait(min(self._timeout / 4, 5)):
            since = self._waiting_since
            if since is not None and time.monotonic() - since > self._timeout:
                self._late = True
                self._process.kill()
                return

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        assert self._process.stdout is not None  # noqa: S101
        self._waiting_since = time.monotonic()
        try:
            count: int = self._process.stdout.readinto(buffer)  # type: ignore[attr-defined]
        finally:
            self._waiting_since = None
        if self._late:
            raise StorageError(f"rclone sent nothing for {self._timeout:g} seconds")
        return count

    def close(self) -> None:
        self._done.set()
        super().close()


class RcloneBackend(StorageBackend):
    name = "rclone"
    #: For `open_range`, where a person is waiting.
    range_timeout_s = 60.0
    #: For `stat`. The viewer sets it; a backup run rather waits.
    stat_timeout_s: float | None = None

    def __init__(
        self,
        remote: str,
        *,
        config: Path | None = None,
        binary: str = "rclone",
        extra_args: Sequence[str] = (),
        transfers: int = 4,
        verify_server_copy: str = "hash",
    ) -> None:
        self.remote = remote if remote.endswith((":", "/")) else f"{remote}/"
        self.verify_server_copy = verify_server_copy
        self.transfers = transfers
        self.binary = binary
        self._base = [binary, *(("--config", str(config)) if config else ()), *extra_args]

    @classmethod
    def from_options(cls, options: Options) -> Self:
        remote = options.string("remote")
        if ":" not in remote and not remote.startswith("/"):
            raise ConfigError("storage option 'remote': expected 'name:path', e.g. 'nextcloud:VK'")
        verify = options.string("verify_server_copy", "hash")
        if verify not in ("hash", "size"):
            raise ConfigError("storage option 'verify_server_copy': must be 'hash' or 'size'")
        config = options.string("config", "")
        return cls(
            remote,
            config=options.path("config") if config else None,
            binary=options.string("binary", "rclone"),
            extra_args=options.strings("extra_args"),
            transfers=options.integer("transfers", 4),
            verify_server_copy=verify,
        )

    @property
    def identity(self) -> str:
        # An on-the-fly remote (":webdav,url=...,pass=...:") can hold credentials.
        if self.remote.startswith(":"):
            return "rclone:" + self.remote.split(",")[0].strip(":") + ":" + self._tail()
        return f"rclone:{self.remote}"

    def _tail(self) -> str:
        return self.remote.rsplit(":", 1)[1]

    # -- process handling ---------------------------------------------------------------

    def _command(self, *args: str) -> list[str]:
        if shutil.which(self.binary) is None:
            if len(self.binary.split()) > 1:  # arguments can hold a password
                raise StorageError(
                    "the program in the 'binary' option was not found; it must be only a name or a"
                    " path, and arguments belong in 'extra_args'"
                )
            raise StorageError(
                f"{self.binary!r} not found; install rclone (https://rclone.org/install/) or set "
                "the 'binary' option"
            )
        return [*self._base, *args]

    def _run(
        self,
        *args: str,
        stdin: IO[bytes] | None = None,
        ok: Sequence[int] = (0,),
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        try:
            result = subprocess.run(
                self._command(*args),
                stdin=stdin if stdin is not None else subprocess.DEVNULL,
                capture_output=True,
                check=False,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise StorageError(f"rclone {args[0]} took more than {timeout:g} seconds") from None
        if result.returncode not in ok:
            raise self._error(args[0], result.returncode, result.stderr)
        return result

    def _error(self, action: str, code: int, stderr: bytes) -> StorageError:
        text = stderr.decode(errors="replace")
        # rclone may repeat the remote, and options inside its name can hold a password.
        if inline := re.match(r":?[^:,/]+,(.+):", self.remote):
            # rclone may print the name in quotes, with a backslash before each " and \.
            for form in (json.dumps(inline[1], ensure_ascii=False)[1:-1], inline[1]):
                text = text.replace(form, "[options hidden]")
        lines = text.strip().splitlines()
        reason = redact(lines[-1])[-300:] if lines else "no error output"
        return StorageError(f"rclone {action} failed (exit {code}): {reason}")

    def _remote(self, rel: str) -> str:
        return self.remote + check_rel(rel)

    # -- primitives ---------------------------------------------------------------------

    def _write(self, local: Path, rel: str) -> None:
        # Sidecars change without changing size, and some WebDAV servers report unreliable
        # times, so rclone must not decide by itself that a file is up to date.
        self._run("copyto", "--ignore-times", str(local.absolute()), self._remote(rel))

    def put_stream(self, stream: IO[bytes], rel: str, size: int) -> None:
        process = subprocess.Popen(
            self._command("rcat", "--size", str(size), self._remote(rel)),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        assert process.stdin is not None and process.stderr is not None  # noqa: S101
        sent = 0
        try:
            while chunk := stream.read(CHUNK):
                process.stdin.write(chunk)
                sent += len(chunk)
            process.stdin.close()
        except BrokenPipeError:
            pass  # rclone gave up early; its exit code and stderr say why
        except BaseException:
            process.kill()
            process.wait()
            raise
        stderr = process.stderr.read()
        process.stderr.close()
        if code := process.wait():
            raise self._error("rcat", code, stderr)
        if sent != size:
            # Older rclone versions accept a short stream silently; never keep a
            # truncated object.
            self._run("deletefile", self._remote(rel), ok=(0, *_NOT_FOUND))
            raise StorageError(f"rcat {rel}: sent {sent} bytes, expected {size}")

    def stat(self, rel: str) -> FileStat | None:
        result = self._run(
            "lsjson", "--stat", "--no-modtime", "--no-mimetype", self._remote(rel),
            ok=(0, *_NOT_FOUND), timeout=self.stat_timeout_s,
        )  # fmt: skip
        if result.returncode != 0:
            return None
        info: dict[str, Any] | None = json.loads(result.stdout or b"null")
        if not info or info.get("IsDir"):
            return None
        return FileStat(rel, int(info["Size"]))

    def list(self, prefix: str = "") -> Iterator[FileStat]:
        target = self._remote(prefix) if prefix else self.remote
        result = self._run(
            "lsjson", "-R", "--files-only", "--no-modtime", "--no-mimetype", target,
            ok=(0, *_NOT_FOUND),
        )  # fmt: skip
        if result.returncode != 0:
            return
        for item in json.loads(result.stdout):
            path = f"{prefix}/{item['Path']}" if prefix else item["Path"]
            yield FileStat(path, int(item["Size"]))

    def open_read(self, rel: str) -> AbstractContextManager[IO[bytes]]:
        return self._cat(rel)

    def open_range(self, rel: str, start: int, length: int) -> AbstractContextManager[IO[bytes]]:
        options = ("--offset", str(start), "--count", str(length))
        return self._cat(rel, *options, timeout=self.range_timeout_s)

    @contextmanager
    def _cat(self, rel: str, *options: str, timeout: float | None = None) -> Iterator[IO[bytes]]:
        with tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(
                self._command("cat", *options, self._remote(rel)),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=errors,
                bufsize=-1 if timeout is None else 0,
            )
            assert process.stdout is not None  # noqa: S101
            output: IO[bytes] = process.stdout
            if timeout is not None:
                output = io.BufferedReader(_Watched(process, timeout), CHUNK)
            try:
                yield output
                complete = not output.read(1)
            except BaseException:
                process.kill()
                raise
            finally:
                output.close()
                process.stdout.close()
                code = process.wait()
            if complete and code:
                errors.seek(0)
                raise self._error("cat", code, errors.read())

    def _copy(self, src: str, dst: str) -> None:
        """Server-side when the remote supports it; otherwise rclone streams the data."""
        self._run("copyto", self._remote(src), self._remote(dst))

    def _delete(self, rel: str) -> None:
        self._run("deletefile", self._remote(rel))

    def copy(self, src: str, dst: str, sha256: str | None = None) -> None:
        if self.verify_server_copy == "hash":
            super().copy(src, dst, sha256)
            return
        source = self.stat(src)
        if source is None:
            raise StorageError(f"not found: {src}")
        if self.exists(dst):
            raise StorageError(f"refusing to overwrite {dst}")
        self._copy(src, dst)
        copied = self.stat(dst)
        if copied is None or copied.size != source.size:
            raise StorageError(f"size mismatch after copying to {dst}")

    def download(self, rel: str, dest: Path) -> None:
        self._run("copyto", self._remote(rel), str(dest.absolute()))

    def check(self) -> None:
        self._run("lsf", "--max-depth", "1", self.remote, ok=(0, *_NOT_FOUND))

    # -- batches ------------------------------------------------------------------------

    def put_tree(self, root: Path, files: Mapping[str, str]) -> dict[str, str]:
        """Small files share one rclone process; then their hashes are read back."""
        small = {r: s for r, s in files.items() if (root / r).stat().st_size <= _BATCH_LIMIT}
        errors = super().put_tree(root, {r: s for r, s in files.items() if r not in small})
        if not small:
            return errors
        with tempfile.TemporaryDirectory(prefix="vkbackup-") as tmp:
            listing = Path(tmp) / "files.txt"
            listing.write_text("".join(f"{check_rel(rel)}\n" for rel in small), "utf-8")
            selection = ("--files-from-raw", str(listing))
            reason = "read-back mismatch"
            try:
                self._run(
                    "copy", "--ignore-times", "--no-traverse", "--transfers", str(self.transfers),
                    *selection, str(root.absolute()), self.remote,
                )  # fmt: skip
            except StorageError as exc:
                reason = str(exc)  # some files may have arrived; the hashes decide
            try:
                result = self._run(
                    "hashsum", "sha256", "--download", *selection, self.remote, ok=range(256)
                )
            except StorageError as exc:
                return errors | dict.fromkeys(small, str(exc))
        lines = result.stdout.decode(errors="replace").splitlines()
        stored = {m[2]: m[1] for line in lines if (m := _HASH_LINE.match(line))}
        return errors | {rel: reason for rel, sha in small.items() if stored.get(rel) != sha}
