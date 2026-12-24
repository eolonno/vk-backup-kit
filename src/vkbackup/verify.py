"""`vkbackup verify`: read every stored original again and compare hashes."""

from __future__ import annotations

import logging
from collections import Counter

from vkbackup import progress
from vkbackup.catalog import Catalog
from vkbackup.config import Config
from vkbackup.errors import StorageError
from vkbackup.layout import ORIGINAL_VARS, Template, hash_values
from vkbackup.logs import log_event
from vkbackup.storage import StorageBackend, storage_name

log = logging.getLogger("vkbackup.verify")


def verify_storage(
    cfg: Config, catalog: Catalog, backend: StorageBackend, *, requeue: bool = False
) -> Counter[str]:
    """Counts of ok, missing and damaged files.

    Files that are present but were recorded for another backend are adopted, which makes
    it possible to copy a backup elsewhere and then switch the configuration.
    """
    layout = Template(cfg.storage.layout, ORIGINAL_VARS, "storage.layout")
    name = storage_name(cfg, backend)
    recorded = {f.sha256: f.path for f in catalog.stored_files(name)}
    files = catalog.known_files()
    counts: Counter[str] = Counter()
    for number, (sha, ext) in enumerate(files, 1):
        path = recorded.get(sha) or layout.render(hash_values(sha, ext))
        if not backend.exists(path):
            result = "missing"
        else:
            try:
                result = "ok" if backend.sha256(path) == sha else "damaged"
            except StorageError as exc:
                log.error("cannot read %s: %s", path, exc)
                result = "unreadable"
        counts[result] += 1
        if result == "ok":
            if sha not in recorded:
                catalog.mark_stored(sha, name, path)
        elif result != "unreadable":
            log.error("%s: %s", result, path)
            if requeue:
                catalog.requeue(sha, name)
        catalog.commit()
        progress.report(number, len(files))
        if number % cfg.logging.progress_every == 0:
            log.info("verified %d/%d", number, len(files))
    log_event(log, "verify_done", f"verify: {dict(counts)}", **counts)
    return counts
