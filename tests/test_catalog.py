from __future__ import annotations

import logging
import os
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests import fake_export as fx
from vkbackup import catalog as catalog_module
from vkbackup.catalog import Catalog
from vkbackup.config import ScopeConfig
from vkbackup.errors import BadExportError, VkBackupError
from vkbackup.indexer import imported_exports, index_export
from vkbackup.models import Status
from vkbackup.report import estimate

ALL = ScopeConfig()


@pytest.fixture
def indexed(catalog, make_config) -> Catalog:
    index_export(make_config(), catalog)
    return catalog


def test_index_is_idempotent(indexed, make_config):
    expected = {"conversations": 4, "messages": 6, "attachments": 10}
    assert indexed.totals() == expected
    assert index_export(make_config(), indexed) == expected
    assert (fx.TEAM, "Team: A/B", "group") in indexed.conversations()


def test_a_newer_export_refreshes_links_and_keeps_results(indexed, make_config, tmp_path):
    first = indexed.queue(ALL, kinds=["photo"])[0]
    indexed.record(first.att_id, Status.VERIFIED, "r", sha256="x")
    message = fx.Msg(
        1, "8:21:08 pm on 17 Aug 2018", attachments=[("Photo", "https://a.userapi.com/new.jpg")]
    )
    fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice Renamed", [message])})
    index_export(make_config(), indexed)
    row = indexed.db.execute("SELECT url FROM attachments WHERE msg_id = '1'").fetchone()
    assert row[0].endswith("new.jpg") and indexed.totals()["messages"] == 6
    counts = {status: n for *_, status, n in indexed.status_counts(ScopeConfig(chat_kinds=("dm",)))}
    assert counts[Status.VERIFIED] == 1


MOMENT = "8:21:08 pm on 17 Aug 2018"
FIRST, SECOND, LAST = 2_000_000_011, 2_000_000_012, 2_000_000_013


def import_dated(catalog, cfg, age, chats, *, broken=False):
    """Import an archive that is ``age`` seconds old. A broken one has a damaged last page."""
    path = cfg.export_path
    if broken:
        chats = {**chats, LAST: ("Broken", [fx.Msg(n, MOMENT) for n in range(500, 700)])}
    data = fx.build(path, chats).read_bytes()
    if broken:
        middle = data.rindex(MOMENT.encode())
        path.write_bytes(data[:middle] + b"9" + data[middle + 1 :])
    os.utime(path, (time.time() - age,) * 2)
    if broken:
        with pytest.raises(BadExportError):
            index_export(cfg, catalog)
    else:
        index_export(cfg, catalog)


def one(name, text="text"):
    link = f"https://a.userapi.com/{name}.jpg"
    return fx.Msg(1, MOMENT, name=name, attachments=[("Photo", link)], text=text)


def content(catalog, peer=FIRST):
    return catalog.db.execute(
        "SELECT title, sender_name, url, text FROM conversations JOIN messages USING (peer_id)"
        " JOIN attachments USING (peer_id, msg_id) LEFT JOIN message_text USING (peer_id, msg_id)"
        " WHERE peer_id = ? AND msg_id = '1'",
        (peer,),
    ).fetchone()


@pytest.mark.parametrize(("text", "old"), [("new text", "old text"), ("new text", ""), ("", "")])
def test_an_older_export_only_adds_to_a_newer_damaged_one(catalog, make_config, text, old):
    cfg = make_config()
    import_dated(catalog, cfg, 100, {FIRST: ("New", [one("new", text)])}, broken=True)
    newer = tuple(content(catalog))
    assert newer[1] == "new" and newer[2].endswith("new.jpg")
    older = {FIRST: ("Old", [one("old", old), fx.Msg(2, MOMENT)])}
    import_dated(catalog, cfg, 200, older)
    assert tuple(content(catalog)) == newer
    assert catalog.totals()["messages"] == 2  # the missing one was added
    import_dated(catalog, cfg, 150, older)  # it is still known where the chat came from
    assert tuple(content(catalog)) == newer
    import_dated(catalog, cfg, 50, {FIRST: ("Newest", [one("newest")])})
    assert content(catalog)[0] == "Newest" and content(catalog)[2].endswith("newest.jpg")


def test_an_older_export_only_adds_after_a_newer_one_was_stopped(catalog, make_config, monkeypatch):
    """The note is written with each chat, because nothing runs after a `kill -9`."""
    cfg = make_config()
    original = Catalog.upsert_conversation

    def stop(self, peer, *args, **more):
        if peer == SECOND:
            raise KeyboardInterrupt
        original(self, peer, *args, **more)

    both = {FIRST: ("New", [one("new")]), SECOND: ("New", [one("new")])}
    with monkeypatch.context() as patch:
        patch.setattr(Catalog, "upsert_conversation", stop)
        with pytest.raises(KeyboardInterrupt):
            import_dated(catalog, cfg, 100, both)
    catalog.db.rollback()
    import_dated(catalog, cfg, 200, {peer: ("Old", [one("old")]) for peer in both})
    assert content(catalog)[0] == "New" and content(catalog)[2].endswith("new.jpg")
    assert content(catalog, SECOND)[0] == "Old"
    import_dated(catalog, cfg, 100, both)
    assert content(catalog, SECOND)[0] == "New"
    # Complete, so nothing is left to protect.
    assert not catalog.db.execute("SELECT * FROM meta WHERE key LIKE 'partial%'").fetchall()


def test_a_note_is_written_only_for_its_own_chat(catalog, make_config):
    """Writing all notes again with each chat would make large imports slow."""
    cfg, written = make_config(), []
    catalog.db.set_trace_callback(
        lambda sql: written.append(sql) if "partial" in sql and "INSERT" in sql else None
    )
    import_dated(catalog, cfg, 100, {peer: ("Chat", [one("x")]) for peer in (FIRST, SECOND)})
    assert [(str(FIRST) in sql, str(SECOND) in sql) for sql in written] == [
        (True, False),
        (False, True),
    ]


def test_a_chat_that_a_later_export_does_not_have_stays_protected(catalog, make_config):
    cfg = make_config()
    import_dated(catalog, cfg, 100, {FIRST: ("New", [one("new")])}, broken=True)
    import_dated(catalog, cfg, 50, {SECOND: ("Other", [one("other")])})
    import_dated(catalog, cfg, 200, {FIRST: ("Old", [one("old")])})
    assert content(catalog)[0] == "New"


def test_a_damaged_export_dated_ahead_does_not_end_the_protection(catalog, make_config):
    cfg = make_config()
    import_dated(catalog, cfg, 100, {FIRST: ("New", [one("new")])}, broken=True)
    import_dated(catalog, cfg, -7200, {FIRST: ("Ahead", [one("ahead")])}, broken=True)
    import_dated(catalog, cfg, 200, {FIRST: ("Old", [one("old")])})
    assert content(catalog)[0] == "Ahead"


def test_many_exports_are_remembered(catalog, make_config):
    for age in (500, 400, 300, 200):
        import_dated(catalog, make_config(), age, {FIRST: ("Chat", [one("x")])})
    assert len(imported_exports(catalog)) == 4


def test_an_older_damaged_export_does_not_claim_newer_chats(catalog, make_config):
    cfg = make_config()
    import_dated(catalog, cfg, 100, {FIRST: ("New", [one("new")])}, broken=True)
    both = {FIRST: ("Old", [one("old")]), SECOND: ("Second", [one("second")])}
    import_dated(catalog, cfg, 300, both, broken=True)
    import_dated(catalog, cfg, 200, {peer: ("Middle", [one("middle")]) for peer in both})
    assert content(catalog)[0] == "New"
    assert content(catalog, SECOND)[0] == "Middle"


@pytest.mark.parametrize(
    ("key", "note"), [("partial:1", "x"), ("partial:x", "7"), ("partial:", ""), ("partial", "[]")]
)
def test_a_strange_note_about_damaged_exports_is_ignored(indexed, make_config, key, note):
    indexed.set_meta(key, note)
    assert index_export(make_config(), indexed)["messages"] == 6


def test_another_account_is_refused(indexed, make_config):
    indexed.set_meta("owner_id", "5")
    with pytest.raises(BadExportError, match="different VK account"):
        index_export(make_config(), indexed)


@pytest.mark.parametrize(
    ("scope", "count"),
    [
        ({}, 10),
        ({"chat_kinds": ("group",)}, 2),
        ({"include_chats": ("alice*",)}, 8),
        ({"include_chats": (fx.TEAM,)}, 2),
        ({"exclude_chats": ("Alice*", fx.TEAM)}, 0),
        ({"attachment_types": ("photo",)}, 4),
        ({"own_uploads_only": True}, 2),
        ({"date_from": date(2019, 1, 1), "date_to": date(2019, 12, 31)}, 7),
    ],
)
def test_scope(indexed, scope, count):
    assert len(indexed.queue(ScopeConfig(**scope))) == count


def test_queue_order(indexed):
    """No-link items, then own uploads, then others; known-bad items last."""
    queue = indexed.queue(ALL)
    assert [q.url_kind for q in queue[:2]] == ["none", "none"]
    assert [q.msg_id for q in queue[2:4]] == ["2", "2"]
    indexed.record(queue[2].att_id, Status.RETRYABLE, "r")
    indexed.record(queue[2].att_id, Status.RETRYABLE, "r")
    indexed.record(queue[3].att_id, Status.RETRYABLE, "r")
    assert [q.att_id for q in indexed.queue(ALL)[-2:]] == [queue[3].att_id, queue[2].att_id]


def test_queue_selection(indexed):
    ids = [q.att_id for q in indexed.queue(ALL)]
    for att_id, status in zip(
        ids,
        [Status.VERIFIED, Status.AUTH_REQUIRED, Status.NOT_A_FILE, Status.RETRYABLE],
        strict=False,
    ):
        indexed.record(att_id, status, "r")
    size = lambda **kw: len(indexed.queue(ALL, **kw))  # noqa: E731
    assert size() == 7
    assert size(session=True) == 8
    assert size(retry_failed=True) == 9


def test_newer_schema_is_refused(tmp_path):
    cat = Catalog(tmp_path / "c.sqlite")
    cat.db.execute("PRAGMA user_version = 99")
    cat.close()
    with pytest.raises(VkBackupError, match="newer version"):
        Catalog(tmp_path / "c.sqlite")


def texts(catalog: Catalog) -> dict[str, str]:
    return dict(catalog.db.execute("SELECT msg_id, text FROM message_text"))


def matches(catalog: Catalog, query: str) -> list[str]:
    rows = catalog.db.execute(
        "SELECT t.msg_id FROM message_fts JOIN message_text t ON t.id = message_fts.rowid"
        " WHERE message_fts MATCH ? ORDER BY t.id",
        (query,),
    )
    return [r[0] for r in rows]


def reindex(catalog, make_config, tmp_path, *messages: fx.Msg, **tables) -> None:
    fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice Example", list(messages))})
    index_export(make_config(**tables), catalog)


def said(msg_id: int, text: str) -> fx.Msg:
    return fx.Msg(msg_id, "8:00:00 am on 4 Mar 2019", text=text)


def test_text_is_indexed_for_search(catalog, make_config, tmp_path):
    reindex(
        catalog, make_config, tmp_path, said(1, "Ёлка и МИР 🎉"), said(2, ""), said(3, "Café"),
    )  # fmt: skip
    assert texts(catalog) == {"1": "Ёлка и МИР 🎉", "3": "Café"}
    assert matches(catalog, "мир") == ["1"]
    assert matches(catalog, "елка") == ["1"]  # ё and е are interchangeable in Russian
    assert matches(catalog, "cafe") == ["3"]
    assert catalog.has_text


def test_reindexing_updates_text_and_search(catalog, make_config, tmp_path):
    reindex(catalog, make_config, tmp_path, said(1, "старое"), said(2, "исчезнет"), said(3, "same"))
    before = catalog.db.execute("SELECT id FROM message_text WHERE msg_id = '3'").fetchone()[0]
    for _ in range(2):
        reindex(catalog, make_config, tmp_path, said(1, "новое"), said(2, ""), said(3, "same"))
        assert texts(catalog) == {"1": "новое", "3": "same"}
        assert [matches(catalog, q) for q in ("старое", "исчезнет", "новое")] == [[], [], ["1"]]
    after = catalog.db.execute("SELECT id FROM message_text WHERE msg_id = '3'").fetchone()[0]
    assert before == after
    catalog.db.execute("INSERT INTO message_fts(message_fts, rank) VALUES('integrity-check', 1)")


def test_text_can_be_turned_off_and_is_then_removed(catalog, make_config, tmp_path):
    reindex(catalog, make_config, tmp_path, said(1, "Verschwiegenes"))
    reindex(catalog, make_config, tmp_path, said(1, "Verschwiegenes"), export={"index_text": False})
    assert not texts(catalog) and not matches(catalog, "verschwiegenes") and not catalog.has_text
    catalog.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert b"erschwiegenes" not in catalog.path.read_bytes()


def test_migrates_a_version_1_catalog(tmp_path, make_config, caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("vkbackup"), "propagate", True)
    path = tmp_path / "state" / "catalog.sqlite"
    path.parent.mkdir()
    old = sqlite3.connect(path)
    old.executescript(Path(__file__).with_name("schema_v1.sql").read_text())
    old.execute("INSERT INTO conversations VALUES(2002, 'dm', 'Alice')")
    old.executemany(
        "INSERT INTO messages VALUES(2002, ?, 2002, 'Alice', 0, ?, ?)",
        [("1", "x", "2018-08-17T20:21:08+03:00"), ("7", None, None)],
    )
    old.execute("INSERT INTO attachments VALUES(5, 2002, '1', 0, 'Photo', 'photo', 'u', 'direct')")
    old.execute("INSERT INTO results VALUES(5, 'verified', 'aa', 200, '', 'r', 1, 'now')")
    old.commit()
    old.close()

    catalog = Catalog(path)
    try:
        assert "vkbackup index" in caplog.text and not catalog.has_text
        rows = catalog.db.execute("SELECT msg_id, ts, seq FROM messages ORDER BY msg_id")
        assert [tuple(r) for r in rows] == [("1", 1534526468, 1), ("7", 0, 7)]
        index_export(make_config(), catalog)
        assert catalog.has_text and texts(catalog)["1"] == "text"
        kept = catalog.db.execute("SELECT status FROM results WHERE att_id = 5").fetchone()
        assert kept[0] == "verified"
    finally:
        catalog.close()
    caplog.clear()
    Catalog(path).close()
    assert not caplog.text


def test_an_interrupted_removal_of_texts_is_finished_later(catalog, make_config, tmp_path):
    reindex(catalog, make_config, tmp_path, said(1, "Verschwiegenes"))
    catalog.db.execute("DELETE FROM message_text")  # as if killed before VACUUM
    catalog.db.execute("INSERT INTO message_fts(message_fts) VALUES('rebuild')")
    catalog.set_meta("vacuum_pending", "1")
    catalog.commit()
    catalog.clear_text()
    assert catalog.get_meta("vacuum_pending") is None
    catalog.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert b"erschwiegenes" not in catalog.path.read_bytes()


@pytest.mark.parametrize("version", [0, 1])
def test_several_processes_can_open_a_catalog_first(tmp_path, version):
    path = tmp_path / "c.sqlite"
    if version:
        old = sqlite3.connect(path)
        old.executescript(Path(__file__).with_name("schema_v1.sql").read_text())
        old.executemany(
            "INSERT INTO messages VALUES(1, ?, 1, 'A', 0, NULL, NULL)",
            [(str(i),) for i in range(50_000)],
        )
        old.commit()
        old.close()
    code = "import sys, pathlib; from vkbackup.catalog import Catalog; Catalog(pathlib.Path(sys.argv[1]))"
    running = [
        subprocess.Popen([sys.executable, "-c", code, str(path)], stderr=subprocess.PIPE)
        for _ in range(4)
    ]
    assert [(p.communicate()[1].decode()[-300:], p.returncode)[1] for p in running] == [0] * 4


def test_an_upgrade_that_stops_halfway_changes_nothing(tmp_path, monkeypatch):
    path = tmp_path / "c.sqlite"
    old = sqlite3.connect(path)
    old.executescript(Path(__file__).with_name("schema_v1.sql").read_text())
    old.close()

    def stop(_script):
        yield "CREATE TABLE halfway(x)"
        raise KeyboardInterrupt

    monkeypatch.setattr(catalog_module, "_statements", stop)
    with pytest.raises(KeyboardInterrupt):
        Catalog(path)
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    assert "ts" not in [r[1] for r in db.execute("PRAGMA table_info(messages)")]
    assert not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'halfway'").fetchone()
    db.close()
    monkeypatch.undo()
    Catalog(path).close()


def test_missing_tables_are_added(tmp_path):
    path = tmp_path / "c.sqlite"
    old = sqlite3.connect(path)
    old.executescript(Path(__file__).with_name("schema_v1.sql").read_text())
    for statement in catalog_module.MIGRATIONS[1]:
        old.execute(statement)
    old.execute("PRAGMA user_version = 2")
    old.commit()
    old.close()
    catalog = Catalog(path)
    assert not catalog.has_text
    catalog.close()


def test_removed_texts_wait_for_other_readers(catalog, make_config, tmp_path, caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("vkbackup"), "propagate", True)
    reindex(catalog, make_config, tmp_path, said(1, "Verschwiegenes"))
    catalog.db.execute("PRAGMA busy_timeout = 100")
    reader = Catalog.open_readonly(catalog.path)
    reader.db.execute("BEGIN")
    assert reader.has_text
    catalog.clear_text()
    assert "stop it" in caplog.text and catalog.get_meta("vacuum_pending")
    reader.close()
    catalog.clear_text()
    assert catalog.get_meta("vacuum_pending") is None
    assert b"erschwiegenes" not in catalog.path.read_bytes()


def test_a_failed_migration_changes_nothing(tmp_path):
    path = tmp_path / "c.sqlite"
    old = sqlite3.connect(path)
    old.executescript(Path(__file__).with_name("schema_v1.sql").read_text())
    old.execute("ALTER TABLE messages ADD COLUMN seq")  # makes the second step fail
    old.close()
    with pytest.raises(sqlite3.OperationalError):
        Catalog(path)
    db = sqlite3.connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    assert "ts" not in [r[1] for r in db.execute("PRAGMA table_info(messages)")]
    db.close()


def test_readonly_catalog(indexed):
    indexed.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    reader = Catalog.open_readonly(indexed.path)
    assert reader.totals() == indexed.totals()
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        reader.set_meta("x", "y")
    reader.close()


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_readonly_catalog_on_a_read_only_mount(indexed):
    expected, path = indexed.totals(), indexed.path
    indexed.close()
    path.chmod(0o400)
    path.parent.chmod(0o500)
    try:
        reader = Catalog.open_readonly(path)
        assert reader.totals() == expected
        reader.close()
    finally:
        path.parent.chmod(0o700)


def test_readonly_catalog_needs_the_current_schema(tmp_path):
    with pytest.raises(VkBackupError, match="vkbackup index"):
        Catalog.open_readonly(tmp_path / "none.sqlite")
    assert not (tmp_path / "none.sqlite").exists()
    old = sqlite3.connect(tmp_path / "old.sqlite")
    old.executescript(Path(__file__).with_name("schema_v1.sql").read_text())
    old.close()
    with pytest.raises(VkBackupError, match="older version"):
        Catalog.open_readonly(tmp_path / "old.sqlite")


def test_chosen_chats_only_narrow_the_scope(indexed):
    def size(scope: ScopeConfig, *chats: int) -> int:
        return len(indexed.queue(scope, chats=chats))

    assert size(ALL, fx.TEAM) == 2
    assert size(ALL, 7) == 0
    assert size(ScopeConfig(exclude_chats=(fx.TEAM,)), fx.TEAM) == 0


def test_an_estimate_uses_the_configured_pace(indexed, make_config):
    cfg = make_config()
    slow = replace(cfg, fetch=replace(cfg.fetch, interval_s=2.0, jitter_s=1.0))
    assert estimate(slow, indexed, False, [], []) == {"files": 4, "seconds": 10}
    assert estimate(slow, indexed, False, ["voice"], []) == {"files": 1, "seconds": 2}


def test_an_estimate_counts_a_link_once(indexed, make_config):
    cfg = make_config()
    ref = next(ref for ref in indexed.queue(ALL, kinds=["photo"]) if ref.url)
    before = estimate(cfg, indexed, False, [], [])["files"]
    indexed.db.execute("UPDATE attachments SET url = ? WHERE category = 'photo'", (ref.url,))
    indexed.db.execute(
        "UPDATE attachments SET url_kind = ? WHERE category = 'photo'", (ref.url_kind,)
    )
    once = estimate(cfg, indexed, False, ["photo"], [])["files"]
    assert before > 1 and once == 1
    # The file is already there from another message, so there is no request at all.
    indexed.add_file("a" * 64, 1, "jpg", "image/jpeg", None)
    indexed.record(ref.att_id, Status.VERIFIED, "r", sha256="a" * 64)
    assert estimate(cfg, indexed, False, ["photo"], [])["files"] == 0


def test_an_estimate_also_counts_a_link_that_is_external_elsewhere(indexed, make_config):
    first, second = [ref for ref in indexed.queue(ALL) if ref.url_kind not in ("none", "external")][
        :2
    ]
    cfg = make_config()
    before = estimate(cfg, indexed, False, [], [])["files"]
    indexed.db.execute(
        "UPDATE attachments SET url = ?, url_kind = 'external' WHERE att_id = ?",
        (second.url, first.att_id),
    )
    assert estimate(cfg, indexed, False, [], [])["files"] == before - 1


def test_an_estimate_with_a_plugin_that_takes_everything(indexed, make_config, monkeypatch):
    monkeypatch.setattr("vkbackup.report.Registry.find", lambda *_args: True)
    queue = indexed.queue(ALL)
    assert len(queue) > 3
    indexed.db.execute("UPDATE attachments SET url = ''")  # each one is a file of its own
    assert estimate(make_config(), indexed, False, [], [])["files"] == len(queue)
    indexed.db.execute(
        "UPDATE attachments SET url = 'http://[broken' WHERE att_id = ?", (queue[0].att_id,)
    )
    assert estimate(make_config(), indexed, False, [], [])["files"] == len(queue)


def test_an_estimate_reads_row_by_row(indexed, make_config, monkeypatch):
    monkeypatch.setattr(type(indexed), "queue", None)  # a list of everything
    assert estimate(make_config(), indexed, False, [], [])["files"] == 4


def test_an_estimate_respects_the_pause_per_host(indexed, make_config):
    cfg = make_config()
    slow = replace(
        cfg, fetch=replace(cfg.fetch, interval_s=1.0, jitter_s=0.0, per_host_interval_s=100.0)
    )
    hosts = Counter(
        urlsplit(ref.url).hostname
        for ref in indexed.queue(ALL)
        if ref.url_kind not in ("none", "external")
    )
    plan = estimate(slow, indexed, False, [], [])
    assert plan["seconds"] % 100 == 0 and 100 <= plan["seconds"] <= max(hosts.values()) * 100


@pytest.mark.parametrize("scope", [{"include_chats": ("alice*",)}, {"chat_kinds": ("dm",)}])
def test_chosen_chats_never_add_one_outside_the_scope(indexed, scope):
    assert indexed.queue(ScopeConfig(**scope), chats=[fx.TEAM]) == []
