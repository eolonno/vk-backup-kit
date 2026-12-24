"""Files derived from originals: XMP sidecars and enriched copies.

Everything here can be regenerated, and each step is skipped when its input has not
changed, so running it again is cheap.
"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from vkbackup.catalog import Catalog
from vkbackup.config import Config
from vkbackup.enrichers import Enricher, load_enrichers
from vkbackup.errors import EnrichError, StorageError
from vkbackup.layout import (
    ENRICHED_VARS,
    Action,
    ChatLabels,
    EnrichedLayout,
    Plan,
    Template,
    path_key,
    plan_layout,
    resolve_collisions,
)
from vkbackup.logs import log_event
from vkbackup.metadata import build_xmp
from vkbackup.models import MediaMeta, media_kind
from vkbackup.storage import StorageBackend, enriched_name, storage_name
from vkbackup.util import sha256_file

log = logging.getLogger("vkbackup.derive")

_SIDECAR_BATCH = 200
_MAX_PASSES = 3
_SHA_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")


class Deriver:
    """Creates sidecars and enriched copies and keeps the enriched layout in shape."""

    def __init__(
        self,
        cfg: Config,
        catalog: Catalog,
        primary: StorageBackend,
        enriched: StorageBackend,
    ) -> None:
        self.cfg = cfg
        self.catalog = catalog
        self.primary = primary
        self.enriched = enriched
        self.primary_name = storage_name(cfg, primary)
        self.enriched_name = enriched_name(cfg, enriched)
        self.enrichers: list[Enricher] = []
        if cfg.enriched.enabled:
            for enricher in load_enrichers():
                if problem := enricher.problem():
                    log.warning("%s copies are skipped: %s", enricher.name, problem)
                else:
                    self.enrichers.append(enricher)

    # -- shared -------------------------------------------------------------------------

    def _metas(self, shas: Iterable[str] | None = None) -> list[MediaMeta]:
        wanted = None if shas is None else list(shas)
        files = {f.sha256: f for f in self.catalog.stored_files(self.primary_name, wanted)}
        return [
            MediaMeta(files[sha], occurrences[0], occurrences)
            for sha, occurrences in self.catalog.occurrences(wanted)
            if sha in files
        ]

    def _enricher(self, meta: MediaMeta) -> Enricher | None:
        """The enricher for a file, or None if no enriched copy is wanted."""
        cfg, file = self.cfg.enriched, meta.file
        if media_kind(file.ext, file.media_type) not in cfg.kinds:
            return None
        if cfg.max_mb and file.size > cfg.max_mb * 1024 * 1024:
            return None
        return next((e for e in self.enrichers if e.supports(meta)), None)

    def _layout(self) -> EnrichedLayout:
        return EnrichedLayout(
            Template(self.cfg.enriched.template, ENRICHED_VARS, "enriched.template"),
            ChatLabels(self.catalog.conversations()),
            self.cfg.enriched.prefix,
        )

    @contextmanager
    def _workdir(self) -> Iterator[Path]:
        self.cfg.state.dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="tmp-", dir=self.cfg.state.dir) as tmp:
            yield Path(tmp)

    # -- regenerate ---------------------------------------------------------------------

    def process(
        self,
        shas: Iterable[str] | None = None,
        sources: Mapping[str, Path] | None = None,
        *,
        force: bool = False,
        limit: int | None = None,
    ) -> Counter[str]:
        """Bring sidecars and enriched copies up to date.

        ``sources`` may name local copies of originals, which avoids downloading them.
        """
        stats: Counter[str] = Counter()
        metas = self._metas(shas)
        if self.cfg.metadata.sidecars:
            stats += self._sidecars(metas, force, limit)
        if self.enrichers:
            stats += self._enriched_copies(metas, sources or {}, force, limit)
        return stats

    def _sidecars(self, metas: list[MediaMeta], force: bool, limit: int | None) -> Counter[str]:
        stats: Counter[str] = Counter()
        target = self.primary_name
        known = {} if force else self.catalog.sidecar_digests(target)
        todo: list[tuple[MediaMeta, bytes, str]] = []

        def write() -> None:
            if not todo:
                return
            with self._workdir() as work:
                files = {}
                for meta, xmp, digest in todo:
                    rel = f"{meta.file.path}.xmp"
                    (work / rel).parent.mkdir(parents=True, exist_ok=True)
                    (work / rel).write_bytes(xmp)
                    files[rel] = digest
                errors = self.primary.put_tree(work, files)
            for meta, _xmp, digest in todo:
                if error := errors.get(f"{meta.file.path}.xmp"):
                    stats["errors"] += 1
                    log.error("sidecar for %s failed: %s", meta.file.sha256[:12], error)
                else:
                    self.catalog.set_sidecar(meta.file.sha256, target, digest)
                    stats["sidecars"] += 1
            self.catalog.commit()
            todo.clear()

        planned = 0
        for meta in metas:
            xmp = build_xmp(meta)
            digest = hashlib.sha256(xmp).hexdigest()
            if known.get(meta.file.sha256) == digest:
                continue
            if limit is not None and planned >= limit:
                break
            planned += 1
            todo.append((meta, xmp, digest))
            if len(todo) >= _SIDECAR_BATCH:
                write()
                log.info("sidecars: %d written", stats["sidecars"])
        write()
        return stats

    @staticmethod
    def _digest(meta: MediaMeta, enricher: Enricher) -> str:
        parts = (enricher.name.encode(), str(enricher.version).encode())
        return hashlib.sha256(
            b"\0".join((*parts, build_xmp(meta, all_occurrences=False)))
        ).hexdigest()

    def _enriched_copies(
        self, metas: list[MediaMeta], sources: Mapping[str, Path], force: bool, limit: int | None
    ) -> Counter[str]:
        stats: Counter[str] = Counter()
        layout = self._layout()
        rows: dict[str, dict[str, tuple[str, str | None, str | None]]] = defaultdict(dict)
        placed = {}
        for path, sha, content, digest in self.catalog.enriched_rows(self.enriched_name):
            rows[sha][path_key(path)] = (path, content, digest)
            placed[path_key(path)] = sha
        chosen = [(meta, e) for meta in metas if (e := self._enricher(meta))]
        wanted = resolve_collisions(
            {m.file.sha256: layout.candidates(m.occurrences, m.file.ext) for m, _ in chosen}, placed
        )
        done = 0
        for meta, enricher in chosen:
            sha = meta.file.sha256
            digest = self._digest(meta, enricher)
            have = rows[sha]
            target = {path_key(p): p for p in wanted[sha]}
            outdated = [p for p, _content, d in have.values() if force or d != digest]
            if have.keys() - target.keys():
                stats["misplaced"] += 1  # moving is the job of `organize`
                missing = []
            else:
                missing = [p for key, p in target.items() if key not in have]
            if not outdated and not missing:
                continue
            if limit is not None and done >= limit:
                break
            done += 1
            current = next(((p, c) for p, c, d in have.values() if d == digest and c), None)
            try:
                if outdated or current is None:
                    self._write_copies(meta, enricher, digest, [*outdated, *missing], sources)
                else:
                    for path in missing:
                        self._place(current[0], path, current[1] or "", sha, digest)
            except (EnrichError, StorageError, OSError) as exc:
                stats["errors"] += 1
                log.error("enriched copy of %s failed: %s", sha[:12], exc)
            else:
                stats["enriched"] += 1
            self.catalog.commit()
            if done % self.cfg.logging.progress_every == 0:
                log.info("enriched copies: %d done, %d errors", done, stats["errors"])
        if stats["misplaced"]:
            log.warning(
                "%d files are not where the template puts them; run `vkbackup organize`",
                stats["misplaced"],
            )
        return stats

    def _write_copies(
        self,
        meta: MediaMeta,
        enricher: Enricher,
        digest: str,
        paths: list[str],
        sources: Mapping[str, Path],
    ) -> None:
        file = meta.file
        local = sources.get(file.sha256) or self.primary.local_path(file.path)
        needed = file.size * (1 if local else 2) + (64 << 20)
        with self._workdir() as work:
            if shutil.disk_usage(work).free < needed:
                raise EnrichError("not enough free space in state.dir for a temporary copy")
            if local is None:
                local = work / f"original.{file.ext}"
                self.primary.download(file.path, local)
                if sha256_file(local) != file.sha256:
                    raise StorageError(f"stored original is damaged: {file.path}")
            copy = work / f"enriched.{file.ext}"
            enricher.enrich(local, copy, meta)
            content = sha256_file(copy)
            first, *others = paths
            self._put(copy, first, content, file.sha256, digest)
            for path in others:
                if self.enriched.exists(path):
                    self._put(copy, path, content, file.sha256, digest)
                else:
                    self._place(first, path, content, file.sha256, digest)

    def _put(self, copy: Path, path: str, content: str, sha: str, digest: str) -> None:
        owned = any(r["path"] == path for r in self._rows_for(sha))
        if not owned and sha not in path and self.enriched.exists(path):
            raise StorageError(f"{path} exists and was not created by vkbackup")
        self.enriched.put(copy, path, content)
        self.catalog.set_enriched(self.enriched_name, path, sha, content, digest)

    def _rows_for(self, sha: str) -> list[Mapping[str, str]]:
        rows = self.catalog.db.execute(
            "SELECT path FROM enriched WHERE backend = ? AND sha256 = ?",
            (self.enriched_name, sha),
        )
        return [dict(r) for r in rows]

    def _place(self, src: str, dst: str, content: str, sha: str, digest: str | None) -> None:
        self.enriched.copy(src, dst, content or None)
        self.catalog.set_enriched(self.enriched_name, dst, sha, content or None, digest)

    # -- organize -----------------------------------------------------------------------

    def plan(self) -> Plan:
        """Compare the destination with the template. Lists the destination once."""
        layout = self._layout()
        target = self.enriched_name
        listed = {path_key(s.path): s.path for s in self.enriched.list(self.cfg.enriched.prefix)}
        placed: dict[str, str] = {}
        for path, sha, _content, _digest in self.catalog.enriched_rows(target):
            if path_key(path) in listed:
                placed[path_key(path)] = sha
            else:
                self.catalog.drop_enriched(target, path)  # gone; `metadata` recreates it
        known = dict(self.catalog.known_files())
        for key, path in listed.items():
            if key in placed:
                continue
            match = _SHA_RE.search(path.rsplit("/", 1)[-1])
            sha = match[0] if match and path.endswith(f".{known.get(match[0], '?')}") else ""
            placed[key] = sha
            if sha:  # ours by name, for example after the catalog was rebuilt
                self.catalog.set_enriched(target, path, sha, None, None)
        self.catalog.commit()

        have: dict[str, list[str]] = defaultdict(list)
        for key, sha in placed.items():
            if sha:
                have[sha].append(listed[key])
        candidates = {
            meta.file.sha256: layout.candidates(meta.occurrences, meta.file.ext)
            for meta in self._metas()
            if meta.file.sha256 in have or self._enricher(meta)
        }
        return plan_layout(resolve_collisions(candidates, placed), have, listed.values())

    def organize(self, dry_run: bool = False) -> tuple[Plan, int]:
        """Apply plans until the destination matches. Returns the first plan and errors."""
        first = plan = self.plan()
        self._log_plan(plan)
        if dry_run:
            return first, 0
        errors = 0
        for _ in range(_MAX_PASSES):
            if not plan.actions:
                break
            errors = self._apply(plan.actions)
            plan = self.plan()  # a fresh listing doubles as verification
        if plan.actions and not errors:
            log.warning("%d files are still not in place", len(plan.actions))
        return first, errors or len(plan.actions)

    def _apply(self, actions: list[Action]) -> int:
        target, errors = self.enriched_name, 0
        info = {r["path"]: r for r in self.catalog.enriched_rows(target)}
        for number, action in enumerate(actions, 1):
            row = info.get(action.src)
            content = row["content_sha256"] if row else None
            digest = row["digest"] if row else None
            try:
                if action.kind == "copy":
                    self.enriched.copy(action.src, action.dst, content)
                else:
                    self.enriched.move(action.src, action.dst, content)
            except StorageError as exc:
                errors += 1
                log.error("%s failed: %s", action.kind, exc)
                continue
            self.catalog.set_enriched(target, action.dst, action.sha256, content, digest)
            if action.kind == "move":
                self.catalog.drop_enriched(target, action.src)
            self.catalog.commit()
            if number % self.cfg.logging.progress_every == 0:
                log.info("organize: %d/%d", number, len(actions))
        return errors

    @staticmethod
    def _log_plan(plan: Plan) -> None:
        kinds = Counter(a.kind for a in plan.actions)
        log_event(
            log,
            "organize_plan",
            f"organize: {kinds['copy']} copies, {kinds['move']} moves, "
            f"{len(plan.missing)} without an enriched copy, {len(plan.extra)} extra copies left "
            "alone",
            copies=kinds["copy"],
            moves=kinds["move"],
            missing=len(plan.missing),
            extra=len(plan.extra),
            conflicts=len(plan.conflicts),
        )
        if plan.missing:
            log.info("run `vkbackup metadata` to create the missing copies")
        for path in plan.conflicts[:20]:
            log.warning("target is taken by another file: %s", path)
