"""`vkbackup index`: read the export into the catalog."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import replace
from itertools import groupby

from vkbackup import progress
from vkbackup.catalog import Catalog
from vkbackup.config import Config
from vkbackup.errors import BadExportError
from vkbackup.export import (
    Fingerprint,
    VkExport,
    conversation_kind,
    fingerprint,
    infer_timezone,
    open_export,
)
from vkbackup.logs import log_event
from vkbackup.publish import IMPORT_RUNNING
from vkbackup.sections import TEXTS, Entry, Sections, page_order, place

log = logging.getLogger("vkbackup.index")

#: In the catalog: which archive was imported last.
LAST_EXPORT = "last_export"
#: And all of them, so that the worker imports each one only once.
EXPORTS = "exports"
_REMEMBERED = 1000
#: With the id of a chat that came from a damaged or unfinished archive: the date of the archive.
#: An older archive only adds to such a chat.
PARTIAL = "partial:"
#: How the pages next to the chats were read last: version of the reader, and for each section the
#: date of the newest archive that had it (`""` for the newest of all). With another version, the
#: worker reads the last archive once more.
SECTIONS = "sections"
SECTIONS_VERSION = 1
_CLOCK_NS = 300 * 10**9


def index_export(cfg: Config, catalog: Catalog) -> dict[str, int]:
    """Idempotent: running it again (also with a newer export) refreshes the catalog."""
    archive = fingerprint(cfg.export_path) if cfg.export_path.is_file() else None
    complete = not catalog.get_meta(IMPORT_RUNNING) and catalog.totals()["conversations"] > 0
    partial = _partial(catalog)
    newer = {peer for peer, date in partial.items() if archive and archive[2] < date}
    # A date in the future says nothing about which archive is newer.
    known = archive is not None and archive[2] <= time.time_ns() + _CLOCK_NS
    date = archive[2] if archive and known else None
    done: set[int] = set()  # chats that were read completely

    def note(peer: int) -> None:
        """Part of the same commit as the chat, so it is right whenever the import ends."""
        done.add(peer)
        if peer not in newer and date is not None:
            partial[peer] = date
            catalog.set_meta(f"{PARTIAL}{peer}", str(date))

    try:
        totals = _index(cfg, catalog, newer, note, date)
    except BadExportError:
        catalog.db.rollback()
        if complete:  # an import only adds, so everything from before is still there
            catalog.delete_meta(IMPORT_RUNNING)
            catalog.commit()
        elif not catalog.totals()["conversations"]:  # nothing of it is left
            catalog.delete_meta(IMPORT_RUNNING)
            catalog.delete_meta("owner_id")
            catalog.commit()
        raise
    for peer in (partial.keys() & done) - newer:
        catalog.delete_meta(f"{PARTIAL}{peer}")
    if archive:
        catalog.set_meta(LAST_EXPORT, json.dumps(archive))
        before = [item for item in imported_exports(catalog) if item != archive]
        catalog.set_meta(EXPORTS, json.dumps([*before, archive][-_REMEMBERED:]))
    catalog.delete_meta(IMPORT_RUNNING)
    catalog.commit()
    return totals


def imported_exports(catalog: Catalog) -> list[Fingerprint]:
    try:
        items = json.loads(catalog.get_meta(EXPORTS) or "[]")
        return [(str(name), int(size), int(changed)) for name, size, changed in items]
    except (ValueError, TypeError, OverflowError):
        return []


def _partial(catalog: Catalog) -> dict[int, int]:
    rows = catalog.db.execute(
        "SELECT substr(key, ?), value FROM meta WHERE key GLOB ?", (len(PARTIAL) + 1, f"{PARTIAL}*")
    )
    dates = {}
    for peer, date in rows:
        with suppress(ValueError, TypeError):
            dates[int(peer)] = int(date)
    return dates


def sections_state(catalog: Catalog) -> tuple[int, dict[str, int]]:
    """(version of the reader or 0, section -> date of the newest archive)"""
    try:
        version, dates = json.loads(catalog.get_meta(SECTIONS) or "[0, {}]")
        return int(version), {str(name): int(date) for name, date in dates.items()}
    except (ValueError, TypeError, OverflowError, AttributeError):
        return 0, {}


def _index_sections(
    export: VkExport, catalog: Catalog, date: int | None, *, with_text: bool
) -> None:
    """Everything next to the chats, in one commit. A page that is damaged costs only itself."""
    _version, dates = sections_state(catalog)

    def is_newest(section: str = "") -> bool:
        return date is None or date >= dates.get(section, date)

    sections = Sections(export)
    found: dict[str, list[Entry]] = {}
    damaged: set[str] = set()
    files: dict[str, tuple[str, int]] = {}
    for name in sorted(set(export.source.names()), key=page_order):
        where = place(name)
        if where.state == "chats" or name.endswith("/"):
            continue
        state, count = str(where.state), 0
        try:
            if where.state == "section":
                entries = sections.entries(name)
                found.setdefault(where.section, []).extend(entries)
                count = len(entries)
                state = "read" if count else "empty"
            elif where.state == "unknown" and name.endswith(".html"):
                count = len(export.items(name))
                state = "unknown" if count else "empty"
            elif where.state == "index" and name.endswith(".html"):
                try:
                    export.items(name)  # only to see whether it can be read
                except PermissionError:  # nothing in it is needed
                    state = "damaged"
        except BadExportError:
            state = "damaged"
            damaged.add(where.section)
        # A name in a folder can have bytes that are not UTF-8.
        files[name.encode("utf-8", "backslashreplace").decode()] = state, count
    for section, entries in found.items():
        if not with_text and section in TEXTS:
            entries = [replace(entry, text=None) for entry in entries]
        refresh = is_newest(section)
        catalog.add_entries(section, entries, complete=section not in damaged, refresh=refresh)
    if is_newest():
        catalog.set_coverage((name, *read) for name, read in files.items())
    if date is not None:  # without one, the archive says nothing about which is newer
        dates |= {section: date for section in ("", *found) if is_newest(section)}
    catalog.set_meta(SECTIONS, json.dumps([SECTIONS_VERSION, dates]))
    catalog.commit()
    if problems := sum(state in ("damaged", "unknown") for state, _count in files.values()):
        log.warning("%d other pages were not read; `vkbackup status` lists them", problems)
    log_event(
        log,
        "sections_done",
        f"indexed {sum(map(len, found.values()))} entries next to the chats",
        entries={section: len(entries) for section, entries in found.items()},
        problems=problems,
    )


def _index(
    cfg: Config,
    catalog: Catalog,
    newer: set[int],
    note: Callable[[int], None],
    date: int | None,
) -> dict[str, int]:
    """Chats in ``newer`` are only completed. ``note`` is called before a chat is committed.

    ``date`` is that of the archive, if it says which one is newer.
    """
    with open_export(cfg.export_path) as source:
        export = VkExport(source, cfg.tz, cfg.export.owner_name)
        owner = export.owner
        known = catalog.get_meta("owner_id")
        if known is not None and known != str(owner.user_id):
            raise BadExportError(
                "this state directory belongs to a different VK account; use another state.dir"
            )
        catalog.set_meta("owner_id", str(owner.user_id))
        catalog.set_meta(IMPORT_RUNNING, "1")
        catalog.commit()

        guess = infer_timezone(export)
        if guess and guess != cfg.export.timezone:
            log.info("export.timezone is %s; the archive suggests %s", cfg.export.timezone, guess)

        if not cfg.export.index_text:
            catalog.clear_text()

        titles = export.titles()
        undated = pages_done = 0
        for number, (peer, pages) in enumerate(groupby(export.pages, key=lambda p: p[0]), 1):
            kind = conversation_kind(peer, owner.user_id)
            fallback = "Saved Messages" if kind == "self" else f"chat {peer}"
            refresh = peer not in newer
            catalog.upsert_conversation(peer, kind, titles.get(peer) or fallback, refresh=refresh)
            for _peer, _page, name in pages:
                messages = export.messages(name)
                undated += sum(m.ts_iso is None for m in messages)
                catalog.add_messages(messages, with_text=cfg.export.index_text, refresh=refresh)
                pages_done += 1
                progress.report(pages_done, len(export.pages))
            note(peer)
            catalog.commit()
            if number % cfg.logging.progress_every == 0:
                log.info("indexed %d chats", number)
        try:
            _index_sections(export, catalog, date, with_text=cfg.export.index_text)
        except BaseException:  # half a section would look as if the rest of it were gone
            catalog.db.rollback()
            raise
    totals = catalog.totals()
    if undated:
        log.warning("%d messages have a date that could not be read", undated)
    log_event(
        log,
        "index_done",
        "indexed {conversations} chats, {messages} messages, {attachments} attachments".format(
            **totals
        ),
        undated=undated,
        **totals,
    )
    return totals
