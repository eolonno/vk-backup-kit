"""SQLite catalog: what the export references, what happened to it, where it is stored."""

from __future__ import annotations

import heapq
import json
import logging
import sqlite3
import time
from collections import Counter, deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from datetime import date, datetime
from fnmatch import fnmatchcase
from operator import itemgetter
from pathlib import Path
from typing import Any

from vkbackup.config import ScopeConfig
from vkbackup.errors import VkBackupError
from vkbackup.export import Message, classify_url, whole_number
from vkbackup.models import CHAT_KINDS, AttachmentRef, Occurrence, Status, StoredFile
from vkbackup.sections import TEXTS, Entry, entry_key
from vkbackup.util import now_iso

log = logging.getLogger("vkbackup.catalog")

SCHEMA_VERSION = 3
TOKENIZER = "unicode61 remove_diacritics 2"
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS conversations(
    peer_id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages(
    peer_id INTEGER NOT NULL,
    msg_id TEXT NOT NULL,
    sender_id INTEGER,
    sender_name TEXT,
    is_self INTEGER NOT NULL DEFAULT 0,
    ts_text TEXT,
    ts_iso TEXT,
    ts INTEGER NOT NULL DEFAULT 0,
    seq INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(peer_id, msg_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_messages_time ON messages(peer_id, ts, seq, msg_id);
CREATE TABLE IF NOT EXISTS message_text(
    id INTEGER PRIMARY KEY,
    peer_id INTEGER NOT NULL,
    msg_id TEXT NOT NULL,
    text TEXT NOT NULL,
    UNIQUE(peer_id, msg_id)
);
CREATE VIEW IF NOT EXISTS message_search AS
    SELECT id, replace(replace(text, 'ё', 'е'), 'Ё', 'Е') AS text FROM message_text;
CREATE VIRTUAL TABLE IF NOT EXISTS message_fts USING fts5(
    text, content='message_search', content_rowid='id',
    tokenize='{TOKENIZER}', prefix='1 2'
);
CREATE TRIGGER IF NOT EXISTS message_text_insert AFTER INSERT ON message_text BEGIN
    INSERT INTO message_fts(rowid, text)
    VALUES(new.id, replace(replace(new.text, 'ё', 'е'), 'Ё', 'Е'));
END;
CREATE TRIGGER IF NOT EXISTS message_text_delete AFTER DELETE ON message_text BEGIN
    INSERT INTO message_fts(message_fts, rowid, text)
    VALUES('delete', old.id, replace(replace(old.text, 'ё', 'е'), 'Ё', 'Е'));
END;
CREATE TRIGGER IF NOT EXISTS message_text_update AFTER UPDATE OF text ON message_text BEGIN
    INSERT INTO message_fts(message_fts, rowid, text)
    VALUES('delete', old.id, replace(replace(old.text, 'ё', 'е'), 'Ё', 'Е'));
    INSERT INTO message_fts(rowid, text)
    VALUES(new.id, replace(replace(new.text, 'ё', 'е'), 'Ё', 'Е'));
END;
CREATE TABLE IF NOT EXISTS attachments(
    att_id INTEGER PRIMARY KEY,
    peer_id INTEGER NOT NULL,
    msg_id TEXT NOT NULL,
    ord INTEGER NOT NULL,
    type TEXT NOT NULL,
    category TEXT NOT NULL,
    url TEXT,
    url_kind TEXT NOT NULL,
    UNIQUE(peer_id, msg_id, ord)
);
CREATE INDEX IF NOT EXISTS idx_attachments_url ON attachments(url) WHERE url IS NOT NULL;
CREATE TABLE IF NOT EXISTS files(
    sha256 TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    ext TEXT NOT NULL,
    media_type TEXT NOT NULL,
    capture_iso TEXT
);
CREATE TABLE IF NOT EXISTS results(
    att_id INTEGER PRIMARY KEY REFERENCES attachments(att_id),
    status TEXT NOT NULL,
    sha256 TEXT,
    http_status INTEGER,
    detail TEXT NOT NULL DEFAULT '',
    run_id TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_results_sha ON results(sha256) WHERE sha256 IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_results_status ON results(status);
CREATE TABLE IF NOT EXISTS stored(
    sha256 TEXT NOT NULL,
    backend TEXT NOT NULL,
    path TEXT NOT NULL,
    stored_at TEXT NOT NULL,
    PRIMARY KEY(sha256, backend)
);
CREATE TABLE IF NOT EXISTS sidecars(
    sha256 TEXT NOT NULL,
    backend TEXT NOT NULL,
    digest TEXT NOT NULL,
    PRIMARY KEY(sha256, backend)
);
CREATE TABLE IF NOT EXISTS enriched(
    backend TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    content_sha256 TEXT,
    digest TEXT,
    PRIMARY KEY(backend, path)
);
CREATE INDEX IF NOT EXISTS idx_enriched_sha ON enriched(sha256);
CREATE TABLE IF NOT EXISTS runs(
    run_id TEXT PRIMARY KEY,
    command TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    params TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entries(
    id INTEGER PRIMARY KEY,
    section TEXT NOT NULL,
    key TEXT NOT NULL,
    number INTEGER NOT NULL,
    position INTEGER NOT NULL,
    current INTEGER NOT NULL,
    group_id TEXT NOT NULL,
    album TEXT NOT NULL,
    person_id INTEGER,
    title TEXT NOT NULL,
    text TEXT,
    url TEXT NOT NULL,
    picture TEXT NOT NULL,
    ts_iso TEXT,
    ts INTEGER NOT NULL,
    date_text TEXT NOT NULL,
    extra TEXT NOT NULL,
    attachments TEXT NOT NULL,
    hidden INTEGER NOT NULL,
    UNIQUE(section, key, number)
);
CREATE INDEX IF NOT EXISTS idx_entries_section ON entries(section, current, position);
CREATE INDEX IF NOT EXISTS idx_entries_person ON entries(person_id) WHERE person_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS coverage(
    name TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    entries INTEGER NOT NULL
);
"""

#: From schema version -> statements that lead to the next one. New tables and indexes need
#: a new ``SCHEMA_VERSION`` with an empty entry here: ``SCHEMA`` then creates them.
MIGRATIONS = {
    1: (
        "ALTER TABLE messages ADD COLUMN ts INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE messages ADD COLUMN seq INTEGER NOT NULL DEFAULT 0",
        "UPDATE messages SET seq = CAST(msg_id AS INTEGER),"
        " ts = COALESCE(CAST(strftime('%s', ts_iso) AS INTEGER), 0)",
    ),
    2: (),
}

_ENTRY_COLUMNS = (
    "section", "key", "number", "position", "current", "group_id", "album", "person_id", "title",
    "text", "url", "picture", "ts_iso", "ts", "date_text", "extra", "attachments", "hidden",
)  # fmt: skip

#: In place of a chat, for pictures of the pages next to the chats.
ARCHIVE_PAGES = 0

#: Prefix in ``meta`` for storages that lost files.
_EMPTIED = "storage:"

_JOIN = """
    FROM attachments a
    JOIN messages m ON m.peer_id = a.peer_id AND m.msg_id = a.msg_id
    JOIN conversations c ON c.peer_id = a.peer_id
    LEFT JOIN results r ON r.att_id = a.att_id
"""


def _match(
    saved: list[tuple[int, str | None, str]], entries: list[Entry], *, replace: bool
) -> list[int | None]:
    """For each entry the id of the saved one that it is, among those with the same key.

    ``saved`` has (id, text, picture). A text never takes the place of another one, except with
    ``replace``, if there is only one on both sides.
    """
    found: list[int | None] = [None] * len(entries)
    left = dict.fromkeys(range(len(entries)))

    def take(name: Callable[[str | None, str], object], unknown: bool = False) -> None:
        places: dict[object, deque[int]] = {}
        for place, (_id, text, picture) in enumerate(saved):
            if place not in used and (text is None or not unknown):
                places.setdefault(name(text, picture), deque()).append(place)
        for number in list(left):
            if same := places.get(name(entries[number].text, entries[number].picture)):
                place = same.popleft()
                used.add(place)
                found[number] = saved[place][0]
                del left[number]

    used: set[int] = set()
    take(lambda text, picture: (text, picture))
    take(lambda text, picture: (text, _file(picture)))  # the address of a picture can change
    take(lambda text, _picture: (text,))
    take(lambda _text, picture: picture, unknown=True)  # saved without texts
    take(lambda _text, picture: _file(picture), unknown=True)
    take(lambda _text, _picture: None, unknown=True)
    if replace and left and len(saved) == len(entries) == 1:
        found[0] = saved[0][0]
    return found


def _entry_values(entry: Entry, position: int, current: bool) -> tuple[object, ...]:
    return (
        position,
        current,
        entry.group,
        entry.album,
        entry.person_id,
        entry.title,
        entry.text,
        entry.url,
        entry.picture,
        entry.ts_iso,
        _unix_time(entry.ts_iso),
        entry.date_text,
        entry.extra,
        json.dumps(entry.attachments, ensure_ascii=False),
        entry.hidden,
    )


def _file(url: str) -> str:
    """The path of an address. The server and the signature can be others in every archive."""
    return url.partition("?")[0].partition("://")[2].partition("/")[2] or url


def _marks(values: Sequence[object]) -> str:
    return ",".join("?" * len(values))


def _statements(script: str) -> Iterator[str]:
    """`executescript` would commit first, so scripts inside a transaction are split."""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""


def _unix_time(ts_iso: str | None) -> int:
    return int(datetime.fromisoformat(ts_iso).timestamp()) if ts_iso else 0


def _order_key(message: Message) -> tuple[int, int]:
    """(Unix time or 0, numeric message id): the order of messages within a chat."""
    return _unix_time(message.ts_iso), max(0, whole_number(message.msg_id) or 0)


def is_damage(exc: sqlite3.Error) -> bool:
    """Whether the file itself is broken, and not only locked or on a disk that fails."""
    code = getattr(exc, "sqlite_errorcode", 0) & 0xFF  # without the details
    return code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def describe(exc: sqlite3.Error) -> str:
    """For messages. Errors of Python itself, unlike those of SQLite, can quote private text."""
    return str(exc) if hasattr(exc, "sqlite_errorcode") else "it has text that cannot be read"


class Catalog:
    """Thin, typed wrapper around the database. Used by one process at a time."""

    #: Stored pictures of entries by address, and ``total_changes`` when they were read.
    _entry_files: tuple[int, dict[str, str]] = (-1, {})

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self._use_wal()
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            self.db.close()
            raise VkBackupError(f"{path} was created by a newer version of vkbackup")
        if version < SCHEMA_VERSION or not self._has_all_tables():
            self._upgrade()

    @classmethod
    def open_readonly(cls, path: Path) -> Catalog:
        """For the viewer: never creates, upgrades or changes anything.

        Reading a WAL database needs its -shm file, which SQLite cannot create on a read-only
        mount. If there is no WAL to read, the file is opened as immutable instead.
        """
        if not path.is_file():
            raise VkBackupError(f"no catalog at {path}; run `vkbackup index` first")
        uri = f"{path.absolute().as_uri()}?mode=ro"
        wal = path.with_name(f"{path.name}-wal")
        attempts = [uri]
        if not wal.exists() or wal.stat().st_size == 0:
            attempts.append(f"{uri}&immutable=1")
        error: sqlite3.Error | None = None
        for attempt in attempts:
            db = sqlite3.connect(attempt, uri=True, check_same_thread=False)
            try:
                version = db.execute("PRAGMA user_version").fetchone()[0]
                db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            except sqlite3.Error as exc:
                db.close()
                error = exc
                continue
            if version != SCHEMA_VERSION:
                db.close()
                wanted = "a newer version" if version > SCHEMA_VERSION else "an older version"
                hint = "" if version > SCHEMA_VERSION else "; run `vkbackup index` once"
                raise VkBackupError(f"{path} was created by {wanted} of vkbackup{hint}")
            catalog = cls.__new__(cls)
            catalog.path, catalog.db = path, db
            db.row_factory = sqlite3.Row
            return catalog
        raise VkBackupError(f"cannot read {path}: {error}")

    def _has_all_tables(self) -> bool:
        """An early development version could stop between the migration and the new tables."""
        query = "SELECT COUNT(*) FROM sqlite_master WHERE name IN ('message_text', 'message_fts')"
        return bool(self.db.execute(query).fetchone()[0] == 2)

    def _use_wal(self) -> None:
        """SQLite does not wait by itself if another process is switching at the same time."""
        deadline = time.monotonic() + 30
        while True:
            try:
                self.db.execute("PRAGMA journal_mode = WAL")
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc) or time.monotonic() > deadline:
                    self.db.close()
                    raise
                time.sleep(0.05)

    def _upgrade(self) -> None:
        """Create or migrate in one transaction, so a failure leaves the old catalog intact."""
        self.db.execute("PRAGMA busy_timeout = 60000")  # another process may be upgrading it
        try:
            self.db.execute("BEGIN IMMEDIATE")
            # Only now is it certain that no other process changes the version.
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise VkBackupError(f"{self.path} was created by a newer version of vkbackup")
            if 0 < version < SCHEMA_VERSION:
                for step in range(version, SCHEMA_VERSION):
                    for statement in MIGRATIONS[step]:
                        self.db.execute(statement)
            for statement in _statements(SCHEMA):
                self.db.execute(statement)
            self.db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self.db.commit()
            self.db.execute("PRAGMA busy_timeout = 5000")
        except BaseException:
            self.db.rollback()
            self.db.close()
            raise
        if 0 < version < SCHEMA_VERSION:
            log.warning(
                "catalog upgraded; run `vkbackup index` once to add what this version"
                " reads from the archive"
            )

    def close(self) -> None:
        self.db.close()

    def commit(self) -> None:
        self.db.commit()

    # -- meta and runs ------------------------------------------------------------------

    def set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?, ?)", (key, value))

    def get_meta(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def delete_meta(self, key: str) -> None:
        self.db.execute("DELETE FROM meta WHERE key = ?", (key,))

    def start_run(self, run_id: str, command: str, params: dict[str, Any]) -> None:
        """Only one run writes at a time, so an older one that never ended was killed."""
        self.db.execute("UPDATE runs SET status = 'interrupted' WHERE status = 'running'")
        self.db.execute(
            "INSERT INTO runs VALUES(?, ?, ?, NULL, 'running', ?)",
            (run_id, command, now_iso(), json.dumps(params, default=str)),
        )
        self.commit()

    def finish_run(self, run_id: str, status: str) -> None:
        self.db.execute(
            "UPDATE runs SET status = ?, finished_at = ? WHERE run_id = ?",
            (status, now_iso(), run_id),
        )
        self.commit()

    # -- indexing -----------------------------------------------------------------------

    def upsert_conversation(
        self, peer_id: int, kind: str, title: str, *, refresh: bool = True
    ) -> None:
        update = "UPDATE SET kind = excluded.kind, title = excluded.title"
        self.db.execute(
            "INSERT INTO conversations VALUES(?, ?, ?) ON CONFLICT(peer_id)"
            f" DO {update if refresh else 'NOTHING'}",
            (peer_id, kind, title),
        )

    def add_messages(
        self, messages: Sequence[Message], *, with_text: bool = True, refresh: bool = True
    ) -> None:
        """Insert or refresh. A newer export brings fresh links for the same attachments.

        Without ``refresh``, only what is missing is added.
        """
        message_update = (
            "UPDATE SET sender_id = excluded.sender_id, sender_name = excluded.sender_name,"
            " is_self = excluded.is_self, ts_text = excluded.ts_text, ts_iso = excluded.ts_iso,"
            " ts = excluded.ts, seq = excluded.seq"
        )
        attachment_update = (
            "UPDATE SET type = excluded.type, category = excluded.category,"
            " url = excluded.url, url_kind = excluded.url_kind"
        )
        text_update = "UPDATE SET text = excluded.text WHERE text <> excluded.text"
        self.db.executemany(
            "INSERT INTO messages(peer_id, msg_id, sender_id, sender_name, is_self, ts_text,"
            " ts_iso, ts, seq) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(peer_id, msg_id)"
            f" DO {message_update if refresh else 'NOTHING'}",
            [
                (
                    m.peer_id,
                    m.msg_id,
                    m.sender_id,
                    m.sender_name,
                    m.is_self,
                    m.ts_text,
                    m.ts_iso,
                    *_order_key(m),
                )
                for m in messages
            ],
        )
        self.db.executemany(
            "INSERT INTO attachments(peer_id, msg_id, ord, type, category, url, url_kind)"
            " VALUES(?, ?, ?, ?, ?, ?, ?) ON CONFLICT(peer_id, msg_id, ord)"
            f" DO {attachment_update if refresh else 'NOTHING'}",
            [
                (m.peer_id, m.msg_id, a.ord, a.type, a.category, a.url, a.url_kind)
                for m in messages
                for a in m.attachments
            ],
        )

        if not with_text:
            return
        self.db.executemany(
            "INSERT INTO message_text(peer_id, msg_id, text) VALUES(?, ?, ?)"
            f" ON CONFLICT(peer_id, msg_id) DO {text_update if refresh else 'NOTHING'}",
            [(m.peer_id, m.msg_id, m.text) for m in messages if m.text],
        )
        if not refresh:
            return
        self.db.executemany(
            "DELETE FROM message_text WHERE peer_id = ? AND msg_id = ?",
            [(m.peer_id, m.msg_id) for m in messages if not m.text],
        )

    def add_entries(
        self, section: str, entries: Sequence[Entry], *, complete: bool, refresh: bool = True
    ) -> None:
        """Save all entries of a section. Nothing is ever deleted.

        If they are ``complete``, all others are no longer current. Without ``refresh``, they come
        from an older archive: only what is missing is added, and it is not current.
        """
        saved: dict[str, list[tuple[int, str | None, str]]] = {}
        numbers: Counter[str] = Counter()
        pictures: dict[int, str] = {}
        for id_, key, number, text, picture in self.db.execute(
            "SELECT id, key, number, text, picture FROM entries WHERE section = ?"
            " ORDER BY current DESC, number",
            (section,),
        ):
            saved.setdefault(key, []).append((id_, text, picture))
            numbers[key] = max(numbers[key], number + 1)
            pictures[id_] = picture
        if refresh and complete:
            self.db.execute("UPDATE entries SET current = 0 WHERE section = ?", (section,))
        groups: dict[str, list[tuple[int, Entry]]] = {}
        for position, entry in enumerate(entries):
            groups.setdefault(entry_key(entry), []).append((position, entry))
        new, known, texts, albums, moved, replaced = [], [], [], [], [], []
        for key, group in groups.items():
            one = group[0][1]
            replace = section not in TEXTS or (section == "photos" and bool(one.url))
            ids = _match(saved.get(key, []), [entry for _, entry in group], replace=replace)
            for (position, entry), id_ in zip(group, ids, strict=True):
                values = _entry_values(entry, position, refresh)
                if id_ is None:
                    new.append((section, key, numbers[key], *values))
                    numbers[key] += 1
                elif refresh:
                    known.append((*values, id_))
                    # Without a link of its own, another file can be another picture.
                    if not entry.url and _file(entry.picture) != _file(pictures[id_]):
                        replaced.append((-id_,))
                    elif entry.picture != pictures[id_]:
                        moved.append((-id_,))
                else:
                    if entry.text is not None:
                        texts.append((entry.text, id_))
                    if entry.album:
                        albums.append((entry.album, id_))
        self.db.executemany(
            f"INSERT INTO entries({', '.join(_ENTRY_COLUMNS)}) VALUES({_marks(_ENTRY_COLUMNS)})",
            new,
        )
        # Without a title, the list of albums is missing or damaged.
        special = {"album": "album = COALESCE(NULLIF(?, ''), album)"}
        update = ", ".join(special.get(name, f"{name} = ?") for name in _ENTRY_COLUMNS[3:])
        self.db.executemany(f"UPDATE entries SET {update} WHERE id = ?", known)
        self.db.executemany("DELETE FROM results WHERE att_id = ?", replaced)
        # What failed at the old address can work at the new one.
        self.db.executemany("DELETE FROM results WHERE att_id = ? AND sha256 IS NULL", moved)
        # What is missing comes back, also from an older archive.
        self.db.executemany("UPDATE entries SET text = ? WHERE id = ? AND text IS NULL", texts)
        self.db.executemany("UPDATE entries SET album = ? WHERE id = ? AND album = ''", albums)

    def set_coverage(self, files: Iterable[tuple[str, str, int]]) -> None:
        """(name, state, entries) of every file of the newest archive that is not a chat."""
        self.db.execute("DELETE FROM coverage")
        self.db.executemany("INSERT INTO coverage VALUES(?, ?, ?)", files)

    def coverage(self) -> list[tuple[str, str, int]]:
        rows = self.db.execute("SELECT name, state, entries FROM coverage ORDER BY name")
        return [tuple(r) for r in rows]

    @property
    def has_text(self) -> bool:
        return self.db.execute("SELECT 1 FROM message_text LIMIT 1").fetchone() is not None

    def clear_text(self) -> None:
        """Remove all texts that people wrote, also from free pages of the file."""
        entries = self.db.execute(
            "UPDATE entries SET text = NULL WHERE text IS NOT NULL"
            f" AND section IN ({_marks(TEXTS)})",
            TEXTS,
        )
        if entries.rowcount:
            self.set_meta("vacuum_pending", "1")
        if self.has_text:
            self.db.execute("DELETE FROM message_text")
            self.db.execute("INSERT INTO message_fts(message_fts) VALUES('rebuild')")
            self.set_meta("vacuum_pending", "1")  # in case we are interrupted before the end
        self.commit()
        if self.get_meta("vacuum_pending"):
            self.db.execute("VACUUM")
            self.db.execute("DELETE FROM meta WHERE key = 'vacuum_pending'")
            self.commit()
            if self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                log.warning(
                    "another program has the catalog open, so the removed texts are still in"
                    " the file; stop it and run `vkbackup index` again"
                )
                self.set_meta("vacuum_pending", "1")
                self.commit()

    def totals(self) -> dict[str, int]:
        return {
            table: self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("conversations", "messages", "attachments")
        }

    def conversations(self) -> list[tuple[int, str, str]]:
        """(peer_id, title, kind)"""
        rows = self.db.execute("SELECT peer_id, title, kind FROM conversations ORDER BY peer_id")
        return [tuple(r) for r in rows]

    # -- scope --------------------------------------------------------------------------

    def _scope_sql(self, scope: ScopeConfig, only: Iterable[int] = ()) -> tuple[str, list[Any]]:
        """WHERE clause for the configured scope (chats go through a temporary table).

        ``only`` narrows it to these chats. It never adds one that the scope leaves out.
        """
        only = set(only)

        def matches(rules: Iterable[int | str], peer: int, title: str) -> bool:
            return any(
                rule == peer
                if isinstance(rule, int)
                else fnmatchcase(title.casefold(), rule.casefold())
                for rule in rules
            )

        chats = [
            (peer,)
            for peer, title, kind in self.conversations()
            if kind in scope.chat_kinds
            and (not only or peer in only)
            and (not scope.include_chats or matches(scope.include_chats, peer, title))
            and not matches(scope.exclude_chats, peer, title)
        ]
        self.db.execute("CREATE TEMP TABLE IF NOT EXISTS scope_chats(peer_id INTEGER PRIMARY KEY)")
        self.db.execute("DELETE FROM scope_chats")
        self.db.executemany("INSERT INTO scope_chats VALUES(?)", chats)

        clauses = ["a.peer_id IN (SELECT peer_id FROM scope_chats)"]
        params: list[Any] = []
        if scope.attachment_types:
            clauses.append(f"a.category IN ({_marks(scope.attachment_types)})")
            params += scope.attachment_types
        if scope.own_uploads_only:
            clauses.append("m.is_self = 1")
        bounds: tuple[tuple[date | None, str], ...] = (
            (scope.date_from, ">="),
            (scope.date_to, "<="),
        )
        for bound, operator in bounds:
            if bound:
                clauses.append(f"substr(m.ts_iso, 1, 10) {operator} ?")
                params.append(bound.isoformat())
        return " AND ".join(clauses), params

    # -- fetching -----------------------------------------------------------------------

    def queue(
        self,
        scope: ScopeConfig,
        *,
        session: bool = False,
        retry_failed: bool = False,
        kinds: Sequence[str] = (),
        chats: Sequence[int] = (),
    ) -> list[AttachmentRef]:
        """All of ``iter_queue`` at once, for work that changes the catalog meanwhile."""
        return list(
            self.iter_queue(
                scope, session=session, retry_failed=retry_failed, kinds=kinds, chats=chats
            )
        )

    def iter_queue(
        self,
        scope: ScopeConfig,
        *,
        session: bool = False,
        retry_failed: bool = False,
        kinds: Sequence[str] = (),
        chats: Sequence[int] = (),
    ) -> Iterator[AttachmentRef]:
        """Attachments that still need work, in a safe order.

        Known-bad items come last, least-tried first, so that a resumed run neither trips
        the circuit breaker right away nor keeps retrying the same few. Among new items the
        owner's own uploads come first.
        """
        done = {Status.VERIFIED, Status.SPOOLED}
        if not retry_failed:
            done |= set(Status) - {Status.RETRYABLE}
        if session:
            done.discard(Status.AUTH_REQUIRED)
        where, params = self._scope_sql(scope, chats)
        if kinds:
            where += f" AND a.category IN ({_marks(kinds)})"
            params += kinds
        skip = sorted(done)
        pictures = [] if chats else self._pictures(scope, kinds, skip)
        rows = self.db.execute(
            "SELECT a.att_id, a.peer_id, a.msg_id, a.ord, a.type, a.category, a.url, a.url_kind,"
            " a.url_kind <> 'none', COALESCE(r.status, '') = 'retryable', COALESCE(r.attempt, 0)"
            f" {_JOIN} WHERE {where} AND (r.status IS NULL OR r.status NOT IN ({_marks(skip)}))"
            " ORDER BY 9, 10, 11, m.is_self DESC, a.att_id",
            (*params, *skip),
        )
        files = ((tuple(row[8:]), AttachmentRef(*row[:8])) for row in rows)
        for _order, ref in heapq.merge(files, pictures, key=itemgetter(0)):
            yield ref

    def _pictures(
        self, scope: ScopeConfig, kinds: Sequence[str], skip: Sequence[str]
    ) -> list[tuple[tuple[int, ...], AttachmentRef]]:
        """Pictures of gifts, albums and the profile, with their place in the queue.

        They count as photos and belong to no chat, so a scope with only some chats leaves them
        out. In ``results``, an entry has its own number with a minus.
        """
        types = scope.attachment_types
        if (
            (kinds and "photo" not in kinds)
            or (types and "photo" not in types)
            or scope.include_chats
            or scope.own_uploads_only
            or set(CHAT_KINDS) - set(scope.chat_kinds)
        ):
            return []
        first, last = scope.date_from, scope.date_to
        rows = self.db.execute(
            "SELECT -e.id, e.picture, COALESCE(r.status, '') = 'retryable', COALESCE(r.attempt, 0)"
            " FROM entries e LEFT JOIN results r ON r.att_id = -e.id"
            " WHERE e.picture <> '' AND e.hidden = 0"
            f" AND (r.status IS NULL OR r.status NOT IN ({_marks(skip)}))"
            " AND (? IS NULL OR substr(e.ts_iso, 1, 10) >= ?)"
            " AND (? IS NULL OR substr(e.ts_iso, 1, 10) <= ?)"
            " ORDER BY 3, 4, e.id",
            (*skip, *[first and first.isoformat()] * 2, *[last and last.isoformat()] * 2),
        )
        found: list[tuple[tuple[int, ...], AttachmentRef]] = []
        for number, url, failed, attempt in rows:
            # The archive shows it as an image, so an address of VK is one, whatever it looks like.
            kind = "external" if classify_url(url) == "external" else "direct"
            ref = AttachmentRef(number, ARCHIVE_PAGES, "", 0, "Photo", "photo", url, kind)
            found.append(((1, failed, attempt), ref))
        return found

    def record(
        self,
        att_id: int,
        status: Status,
        run_id: str,
        *,
        sha256: str | None = None,
        http_status: int | None = None,
        detail: str = "",
    ) -> None:
        self.db.execute(
            "INSERT INTO results(att_id, status, sha256, http_status, detail, run_id, updated_at)"
            " VALUES(?, ?, ?, ?, ?, ?, ?) ON CONFLICT(att_id) DO UPDATE SET"
            " status = excluded.status, sha256 = excluded.sha256,"
            " http_status = excluded.http_status, detail = excluded.detail,"
            " run_id = excluded.run_id, attempt = results.attempt + 1,"
            " updated_at = excluded.updated_at",
            (att_id, status, sha256, http_status, detail, run_id, now_iso()),
        )

    def add_file(
        self, sha256: str, size: int, ext: str, media_type: str, capture_iso: str | None
    ) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO files VALUES(?, ?, ?, ?, ?)",
            (sha256, size, ext, media_type, capture_iso),
        )

    def file_ext(self, sha256: str) -> str | None:
        row = self.db.execute("SELECT ext FROM files WHERE sha256 = ?", (sha256,)).fetchone()
        return row[0] if row else None

    def verified_sha_for_url(self, url: str) -> str | None:
        """A verified (or spooled) file that came from exactly the same link."""
        row = self.db.execute(
            "SELECT r.sha256 FROM attachments a JOIN results r ON r.att_id = a.att_id"
            " WHERE a.url = ? AND r.sha256 IS NOT NULL LIMIT 1",
            (url,),
        ).fetchone()
        if row:
            return str(row[0])
        # ``picture`` has no index, so the few that are stored are read at once.
        if self._entry_files[0] != self.db.total_changes:
            stored = self.db.execute(
                "SELECT e.picture, r.sha256 FROM results r CROSS JOIN entries e ON e.id = -r.att_id"
                " WHERE r.att_id < 0 AND r.sha256 IS NOT NULL"
            )
            self._entry_files = self.db.total_changes, dict(stored.fetchall())
        return self._entry_files[1].get(url)

    def spooled(self) -> list[tuple[str, str]]:
        """(sha256, ext) of downloaded files whose upload is not confirmed yet."""
        rows = self.db.execute(
            "SELECT DISTINCT f.sha256, f.ext FROM results r JOIN files f ON f.sha256 = r.sha256"
            " WHERE r.status = ?",
            (Status.SPOOLED,),
        )
        return [tuple(r) for r in rows]

    def forget_spooled(self, sha256: str) -> None:
        """The spool copy is gone or damaged: queue its attachments again."""
        self.db.execute(
            "DELETE FROM results WHERE sha256 = ? AND status = ?", (sha256, Status.SPOOLED)
        )

    def mark_stored(self, sha256: str, backend: str, path: str) -> None:
        """Called only after a successful read-back."""
        self.db.execute(
            "INSERT OR REPLACE INTO stored VALUES(?, ?, ?, ?)", (sha256, backend, path, now_iso())
        )
        self.db.execute(
            "UPDATE results SET status = ?, updated_at = ? WHERE sha256 = ? AND status = ?",
            (Status.VERIFIED, now_iso(), sha256, Status.SPOOLED),
        )

    def is_stored(self, sha256: str, backend: str) -> bool:
        query = "SELECT 1 FROM stored WHERE sha256 = ? AND backend = ?"
        return self.db.execute(query, (sha256, backend)).fetchone() is not None

    def requeue(self, sha256: str, backend: str) -> None:
        """The stored copy is missing or damaged: fetch the file again."""
        # The last row may go, but the storage stays known, so that it can be filled again.
        self.db.execute("INSERT OR IGNORE INTO meta VALUES(?, '1')", (_EMPTIED + backend,))
        self.db.execute("DELETE FROM stored WHERE sha256 = ? AND backend = ?", (sha256, backend))
        self.db.execute("DELETE FROM results WHERE sha256 = ?", (sha256,))

    # -- stored files -------------------------------------------------------------------

    def _pick(self, column: str, shas: Iterable[str] | None) -> str:
        """SQL condition that restricts ``column`` to ``shas`` (None: no restriction)."""
        if shas is None:
            return "1"
        self.db.execute("CREATE TEMP TABLE IF NOT EXISTS picked(sha256 TEXT PRIMARY KEY)")
        self.db.execute("DELETE FROM picked")
        self.db.executemany("INSERT OR IGNORE INTO picked VALUES(?)", [(s,) for s in shas])
        return f"{column} IN (SELECT sha256 FROM picked)"

    def stored_files(self, backend: str, shas: Iterable[str] | None = None) -> list[StoredFile]:
        rows = self.db.execute(
            "SELECT f.sha256, f.size, f.ext, f.media_type, f.capture_iso, s.path"
            " FROM stored s JOIN files f ON f.sha256 = s.sha256"
            f" WHERE s.backend = ? AND {self._pick('f.sha256', shas)} ORDER BY f.sha256",
            (backend,),
        )
        return [StoredFile(*r) for r in rows]

    def known_files(self) -> list[tuple[str, str]]:
        """(sha256, ext) of every file that some backend holds."""
        rows = self.db.execute(
            "SELECT sha256, ext FROM files WHERE sha256 IN (SELECT sha256 FROM stored)"
            " ORDER BY sha256"
        )
        return [tuple(r) for r in rows]

    def storages(self) -> dict[str, int]:
        """Every storage that was ever used, by its recorded name, and how many files it has."""
        emptied = self.db.execute(
            "SELECT substr(key, ?) FROM meta WHERE key LIKE ? || '%'",
            (len(_EMPTIED) + 1, _EMPTIED),
        )
        counts = {r[0]: 0 for r in emptied}
        rows = self.db.execute("SELECT backend, COUNT(*) FROM stored GROUP BY backend")
        return dict(sorted((counts | {r[0]: r[1] for r in rows}).items()))

    def enriched_storages(self) -> dict[str, int]:
        """The storages with enriched copies, and how many each has."""
        rows = self.db.execute(
            "SELECT backend, COUNT(*) FROM enriched GROUP BY backend ORDER BY backend"
        )
        return {r[0]: r[1] for r in rows}

    def count_only_elsewhere(self, backend: str) -> int:
        """Files stored in some other backend but not in this one."""
        row = self.db.execute(
            "SELECT COUNT(DISTINCT sha256) FROM stored"
            " WHERE sha256 NOT IN (SELECT sha256 FROM stored WHERE backend = ?)",
            (backend,),
        ).fetchone()
        return int(row[0])

    def occurrences(
        self, shas: Iterable[str] | None = None
    ) -> Iterator[tuple[str, tuple[Occurrence, ...]]]:
        """Every verified file with all places it was posted, earliest first."""
        rows = self.db.execute(
            "SELECT a.att_id, r.sha256, a.peer_id, a.msg_id, a.ord, m.ts_text, m.ts_iso,"
            " m.sender_id, m.sender_name, c.title, c.kind"
            f" {_JOIN} WHERE r.status = ? AND {self._pick('r.sha256', shas)}"
            " ORDER BY r.sha256, m.ts_iso IS NULL, m.ts_iso, a.att_id",
            (Status.VERIFIED,),
        )
        group: list[Occurrence] = []
        for row in rows:
            occ = Occurrence(*row)
            if group and group[0].sha256 != occ.sha256:
                yield group[0].sha256, tuple(group)
                group = []
            group.append(occ)
        if group:
            yield group[0].sha256, tuple(group)

    def sidecar_digests(self, backend: str) -> dict[str, str]:
        rows = self.db.execute("SELECT sha256, digest FROM sidecars WHERE backend = ?", (backend,))
        return {r[0]: r[1] for r in rows}

    def set_sidecar(self, sha256: str, backend: str, digest: str) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO sidecars VALUES(?, ?, ?)", (sha256, backend, digest)
        )

    def enriched_rows(self, backend: str) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT path, sha256, content_sha256, digest FROM enriched WHERE backend = ?",
            (backend,),
        ).fetchall()

    def set_enriched(
        self, backend: str, path: str, sha256: str, content: str | None, digest: str | None
    ) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO enriched VALUES(?, ?, ?, ?, ?)",
            (backend, path, sha256, content, digest),
        )

    def drop_enriched(self, backend: str, path: str) -> None:
        self.db.execute("DELETE FROM enriched WHERE backend = ? AND path = ?", (backend, path))

    # -- reporting ----------------------------------------------------------------------

    def status_counts(self, scope: ScopeConfig) -> list[tuple[str, str, str, int]]:
        """(chat kind, category, status or 'pending', count) within the scope."""
        where, params = self._scope_sql(scope)
        rows = self.db.execute(
            f"SELECT c.kind, a.category, COALESCE(r.status, 'pending'), COUNT(*) {_JOIN}"
            f" WHERE {where} GROUP BY 1, 2, 3 ORDER BY 1, 2, 3",
            params,
        )
        return [tuple(r) for r in rows]

    def chat_status_counts(self, scope: ScopeConfig) -> list[tuple[int, str, str, str, int]]:
        """(peer_id, title, kind, status or 'pending', count) within the scope."""
        where, params = self._scope_sql(scope)
        rows = self.db.execute(
            f"SELECT c.peer_id, c.title, c.kind, COALESCE(r.status, 'pending'), COUNT(*) {_JOIN}"
            f" WHERE {where} GROUP BY 1, 4 ORDER BY 1, 4",
            params,
        )
        return [tuple(r) for r in rows]

    def chat_bytes(self, scope: ScopeConfig) -> dict[int, tuple[int, int]]:
        """peer_id -> (unique files, unique bytes) within the scope."""
        where, params = self._scope_sql(scope)
        rows = self.db.execute(
            "SELECT peer_id, COUNT(*), SUM(size) FROM ("
            f" SELECT DISTINCT a.peer_id, r.sha256, f.size {_JOIN}"
            f" JOIN files f ON f.sha256 = r.sha256 WHERE {where} AND r.status = 'verified')"
            " GROUP BY peer_id",
            params,
        )
        return {r[0]: (r[1], r[2]) for r in rows}

    def unique_totals(self) -> tuple[int, int]:
        """(files, bytes) over everything stored."""
        row = self.db.execute(
            "SELECT COUNT(*), COALESCE(SUM(size), 0) FROM files"
            " WHERE sha256 IN (SELECT sha256 FROM stored)"
        ).fetchone()
        return row[0], row[1]

    def last_run(self) -> tuple[object, ...]:
        """(run id, command, status, end) of the run recorded last, whatever the clock said."""
        row = self.db.execute(
            "SELECT run_id, command, status, finished_at FROM runs ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        return tuple(row) if row else ()

    def recent_runs(self, limit: int = 5) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT run_id, command, started_at, finished_at, status FROM runs"
            " ORDER BY started_at DESC, run_id DESC LIMIT ?",
            (limit,),
        ).fetchall()
