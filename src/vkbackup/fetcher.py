"""The fetch loop: resolve, spool, upload, verify, evict. Resumable at any point."""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vkbackup import progress
from vkbackup.catalog import Catalog
from vkbackup.config import Config
from vkbackup.derive import Deriver
from vkbackup.errors import Interrupted, SafetyStop, StorageError, VkBackupError
from vkbackup.layout import ORIGINAL_VARS, Template, hash_values
from vkbackup.logs import log_event
from vkbackup.metadata import capture_time
from vkbackup.models import AttachmentRef, Outcome, Status
from vkbackup.resolvers import Registry, Resolver
from vkbackup.storage import StorageBackend, storage_name
from vkbackup.util import human_bytes, human_duration, sha256_file

log = logging.getLogger("vkbackup.fetch")


@dataclass(slots=True)
class FetchStats:
    queued: int = 0
    attempted: int = 0  # items that needed the network
    reused: int = 0  # same link as an already stored file
    bytes_downloaded: int = 0
    by_status: Counter[str] = field(default_factory=Counter)
    derived: Counter[str] = field(default_factory=Counter)
    stopped: str = ""

    def status_counts(self) -> dict[str, int]:
        return {str(status): n for status, n in self.by_status.items() if n}

    def as_dict(self) -> dict[str, Any]:
        return {
            "queued": self.queued,
            "attempted": self.attempted,
            "reused": self.reused,
            "bytes_downloaded": self.bytes_downloaded,
            "by_status": self.status_counts(),
            "derived": dict(self.derived),
            "stopped": self.stopped or None,
        }


class Fetcher:
    def __init__(
        self,
        cfg: Config,
        catalog: Catalog,
        storage: StorageBackend,
        deriver: Deriver,
        registry: Registry,
        run_id: str,
        stop: threading.Event | None = None,
    ) -> None:
        self.cfg = cfg
        self.catalog = catalog
        self.storage = storage
        self.storage_name = storage_name(cfg, storage)
        self.deriver = deriver
        self.registry = registry
        self.run_id = run_id
        self.stop = stop or threading.Event()
        self.stats = FetchStats()
        self.spool = cfg.state.dir / "spool"
        self._layout = Template(cfg.storage.layout, ORIGINAL_VARS, "storage.layout")
        self._touched: set[str] = set()  # files whose sidecar may need an update
        self._spool_bytes = 0

    # -- main loop ----------------------------------------------------------------------

    def run(
        self,
        queue: Sequence[AttachmentRef],
        *,
        limit: int | None = None,
        max_minutes: float | None = None,
    ) -> FetchStats:
        """Process the queue. Whatever ends the run, finished downloads are uploaded."""
        self.stats.queued = len(queue)
        self._recover_spool()
        network = self._record_offline(queue)
        if limit is not None:
            network = network[:limit]
        deadline = time.monotonic() + max_minutes * 60 if max_minutes else None
        try:
            self._loop(network, deadline)
        except (SafetyStop, Interrupted) as exc:
            self.stats.stopped = str(exc)
            log_event(log, "stopped", f"stopping: {exc}", logging.WARNING, reason=str(exc))
            self.flush()
            raise
        self.flush()
        return self.stats

    def _record_offline(
        self, queue: Sequence[AttachmentRef]
    ) -> list[tuple[AttachmentRef, Resolver]]:
        """Settle everything that needs no request; return the rest."""
        network = []
        for ref in queue:
            if resolver := self.registry.find(ref):
                network.append((ref, resolver))
                continue
            status, detail = self.registry.offline_status(ref)
            self.catalog.record(ref.att_id, status, self.run_id, detail=detail)
            self.stats.by_status[status] += 1
        self.catalog.commit()
        if offline := len(queue) - len(network):
            log.info("%d items settled without a request", offline)
        return network

    def _loop(self, items: list[tuple[AttachmentRef, Resolver]], deadline: float | None) -> None:
        started, total = time.monotonic(), len(items)
        log.info("%d items to fetch", total)
        for number, (ref, resolver) in enumerate(items, 1):
            if self.stop.is_set():
                raise Interrupted("interrupted by the user")
            if deadline and time.monotonic() >= deadline:
                log.info("time limit reached after %d items", number - 1)
                self.stats.stopped = "time limit"
                return
            self._process(ref, resolver)
            progress.report(number, total)
            if self._spool_bytes >= self.cfg.storage.spool_mb * 1024 * 1024:
                self.flush()
            if number % self.cfg.logging.progress_every == 0 or number == total:
                self._progress(number, total, time.monotonic() - started)

    def _progress(self, number: int, total: int, elapsed: float) -> None:
        eta = elapsed / number * (total - number)
        ok = self.stats.by_status[Status.VERIFIED] + self.stats.by_status[Status.SPOOLED]
        log_event(
            log,
            "progress",
            f"{number}/{total} ({number / total:.0%}), {ok} downloaded, "
            f"{human_bytes(self.stats.bytes_downloaded)}, elapsed {human_duration(elapsed)}, "
            f"ETA {human_duration(eta)}",
            done=number,
            total=total,
            eta_s=round(eta),
            by_status=self.stats.status_counts(),
        )

    def _process(self, ref: AttachmentRef, resolver: Resolver) -> None:
        started = time.monotonic()
        if self._reuse(ref):
            return
        work = self.cfg.state.dir / "work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        self.stats.attempted += 1
        size = 0
        try:
            outcome = resolver.resolve(ref, work)
            if outcome.path is not None:
                size = outcome.path.stat().st_size
                status, sha = self._accept(ref, outcome, outcome.path)
            else:
                status, sha = outcome.status, None
        except SafetyStop as exc:
            # Goes to the end of the queue, so the next run starts with something else.
            self.catalog.record(
                ref.att_id, Status.RETRYABLE, self.run_id, detail=f"run stopped: {exc}"[:200]
            )
            self.catalog.commit()
            raise
        except VkBackupError:
            raise
        except OSError as exc:
            raise VkBackupError(f"local I/O error: {exc}") from exc
        except Exception as exc:
            log.exception("resolver %s failed on item %d", resolver.name, ref.att_id)
            status, sha = Status.RETRYABLE, None
            outcome = Outcome(status, detail=f"{resolver.name}: {type(exc).__name__}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.catalog.record(
            ref.att_id,
            status,
            self.run_id,
            sha256=sha,
            http_status=outcome.http_status,
            detail=outcome.detail,
        )
        self.catalog.commit()
        self.stats.by_status[status] += 1
        log_event(
            log,
            "item",
            f"item {ref.att_id} ({ref.category}): {status}"
            + (f" ({outcome.detail})" if outcome.detail else ""),
            logging.INFO if sha is None else logging.DEBUG,
            att_id=ref.att_id,
            category=ref.category,
            resolver=resolver.name,
            status=status,
            http_status=outcome.http_status,
            detail=outcome.detail,
            bytes=size,
            seconds=round(time.monotonic() - started, 2),
        )

    # -- files --------------------------------------------------------------------------

    def _spool_rel(self, sha: str, ext: str) -> str:
        return self._layout.render(hash_values(sha, ext))

    def _state_of(self, sha: str) -> Status | None:
        """Where a known file is: stored, waiting in the spool, or neither."""
        if self.catalog.is_stored(sha, self.storage_name):
            return Status.VERIFIED
        ext = self.catalog.file_ext(sha)
        if ext and (self.spool / self._spool_rel(sha, ext)).is_file():
            return Status.SPOOLED
        return None

    def _reuse(self, ref: AttachmentRef) -> bool:
        """The same link was already fetched for another message."""
        sha = self.catalog.verified_sha_for_url(ref.url) if ref.url else None
        status = self._state_of(sha) if sha else None
        if sha is None or status is None:
            return False
        self.catalog.record(ref.att_id, status, self.run_id, sha256=sha, detail="same link")
        self.catalog.commit()
        self._touched.add(sha)
        self.stats.reused += 1
        self.stats.by_status[status] += 1
        return True

    def _accept(self, ref: AttachmentRef, outcome: Outcome, path: Path) -> tuple[Status, str]:
        """Move a download into the spool unless its content is already there."""
        size, sha = path.stat().st_size, sha256_file(path)
        self.stats.bytes_downloaded += size
        self._touched.add(sha)
        if status := self._state_of(sha):
            return status, sha
        captured = capture_time(path, outcome.ext, outcome.media_type, ref.category)
        self.catalog.add_file(sha, size, outcome.ext, outcome.media_type, captured)
        ext = self.catalog.file_ext(sha) or outcome.ext
        target = self.spool / self._spool_rel(sha, ext)
        target.parent.mkdir(parents=True, exist_ok=True)
        path.replace(target)
        self._spool_bytes += size
        return Status.SPOOLED, sha

    def _recover_spool(self) -> None:
        """Pick up downloads that an earlier run could not upload."""
        expected = {self._spool_rel(sha, ext) for sha, ext in self.catalog.spooled()}
        for path in list(self.spool.rglob("*")):
            if path.is_file():
                if path.relative_to(self.spool).as_posix() in expected:
                    self._spool_bytes += path.stat().st_size
                else:
                    path.unlink()  # never recorded, so it will be downloaded again
        if expected:
            log.info("%d downloads from an earlier run are waiting for upload", len(expected))
            self.flush()

    def flush(self) -> None:
        """Upload the spool, verify by read-back, write metadata, then evict."""
        files: dict[str, str] = {}
        for sha, ext in self.catalog.spooled():
            rel = self._spool_rel(sha, ext)
            if (self.spool / rel).is_file():
                files[rel] = sha
            else:
                self.catalog.forget_spooled(sha)
        self.catalog.commit()
        errors = self.storage.put_tree(self.spool, files) if files else {}
        stored = {rel: sha for rel, sha in files.items() if rel not in errors}
        for rel, sha in stored.items():
            self.catalog.mark_stored(sha, self.storage_name, rel)
        self.catalog.commit()
        moved = self.stats.by_status
        moved[Status.VERIFIED] += moved.pop(Status.SPOOLED, 0)

        failed = {files[rel] for rel in errors}
        self.stats.derived += self.deriver.process(
            self._touched - failed | set(stored.values()),
            {sha: self.spool / rel for rel, sha in stored.items()},
        )
        self._touched.clear()
        for rel in stored:
            (self.spool / rel).unlink()
        self._spool_bytes = sum((self.spool / rel).stat().st_size for rel in errors)
        if stored:
            log_event(log, "flush", f"stored and verified {len(stored)} files", files=len(stored))
        if errors:
            self._upload_failed(files, errors)

    def _upload_failed(self, files: dict[str, str], errors: dict[str, str]) -> None:
        for rel, error in errors.items():
            log.error("upload of %s failed: %s", rel, error)
            if sha256_file(self.spool / rel) != files[rel]:  # the local copy is damaged
                self.catalog.forget_spooled(files[rel])
                (self.spool / rel).unlink()
        self.catalog.commit()
        raise StorageError(
            f"{len(errors)} files could not be stored; they stay in the spool and the next "
            "`vkbackup fetch` uploads them"
        )
