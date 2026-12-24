"""Everything the viewer reads from the catalog, shaped for its JSON API.

Lists are paged by key: a cursor is the id of a message or attachment, and a page holds what
comes directly before or after it. That stays fast at any depth.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, tzinfo
from typing import Any
from urllib.parse import urlsplit

from vkbackup.catalog import TOKENIZER, Catalog
from vkbackup.config import ScopeConfig
from vkbackup.models import VIDEO_EXTS, Status, media_kind
from vkbackup.report import chat_summary

MAX_PAGE = 200
SEARCH_PAGE = 30
_SNIPPET_CHARS = 160
_MARK_ON, _MARK_OFF = "\x02", "\x03"  # the export parser removes control characters
_QUERY_RE = re.compile(r'"([^"]+)"|(\w+)')
_YOUTUBE_RE = re.compile(r"youtube:([\w-]{11})")

_MESSAGE = "m.msg_id, m.sender_id, m.sender_name, m.is_self, m.ts, m.ts_text"
_ATTACHMENT = """
    a.att_id, a.msg_id, a.ord, a.type, a.category, a.url, a.url_kind,
    r.status, r.detail, r.http_status, f.sha256, f.size, f.ext, f.media_type
"""
_FILES = """
    LEFT JOIN results r ON r.att_id = a.att_id
    LEFT JOIN files f ON f.sha256 = r.sha256 AND r.status = 'verified'
"""
_VIDEO_LIST = ", ".join(f"'{ext}'" for ext in sorted(VIDEO_EXTS))
_KIND_SQL = {
    "photo": "f.media_type LIKE 'image/%'",
    "video": "(f.media_type LIKE 'video/%' OR (f.media_type NOT LIKE 'image/%'"
    f" AND f.ext IN ({_VIDEO_LIST})))",
}


class NotFoundError(Exception):
    """The chat, message or attachment is not in the catalog."""


@dataclass(frozen=True, slots=True)
class MediaFile:
    """A stored file and where its copies are, relative to the backends."""

    sha256: str
    size: int
    ext: str
    media_type: str
    original: str | None
    enriched: str | None
    enriched_sha256: str | None


# -- texts for people -------------------------------------------------------------------

_NO_LINK = {
    "forward": "The export does not include the contents of attached messages",
    "sticker": "The export does not include stickers",
    "call": "Call",
    "gift": "The export does not include gifts",
    "poll": "The export does not include polls",
}
_REASONS = {
    Status.SPOOLED: "Downloaded, but not uploaded yet",
    Status.RETRYABLE: "Temporary error; run `vkbackup fetch` again",
    Status.AUTH_REQUIRED: "Needs a login; run `vkbackup fetch --session`",
    Status.EXTERNAL: "Hosted outside VK, not part of the backup",
    Status.UNSUPPORTED: "A VK page without a file to download",
    Status.NOT_A_FILE: "VK sent an empty or damaged file",
    Status.EXCLUDED: "Larger than the configured limit",
}
_DENIED = (
    ("album denied", "In a private album"),
    ("deleted", "Deleted from VK"),
    ("private profile", "The profile is private"),
    ("denied", "Access denied by VK"),
)


def reason(status: str | None, category: str, detail: str, http_status: int | None) -> str:
    """Why there is no file, in words."""
    if status is None:
        return "Not downloaded yet"
    if status == Status.VERIFIED:
        return "The catalog has no details of this file"
    if status == Status.PLACEHOLDER:
        return _NO_LINK.get(category, "The export has no link to it")
    if status == Status.EXCLUDED and detail.lower().startswith("removed"):
        return "Removed from the backup"
    if status == Status.NOT_FOUND_OR_DENIED:
        for text, meaning in _DENIED:
            if text in detail.lower():
                return meaning
        return "Deleted from VK" if http_status in (404, 410) else "Deleted or not accessible"
    return _REASONS.get(Status(status), status) if status in list(Status) else status


def link(url: str | None, url_kind: str, detail: str) -> str | None:
    """A link worth showing: pages, not signed file links, and only http(s)."""
    if match := _YOUTUBE_RE.fullmatch(detail):
        return f"https://www.youtube.com/watch?v={match[1]}"
    if not url or url_kind == "direct":
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme in ("http", "https") and parts.hostname else None


def search_expression(text: str) -> str:
    """FTS5 query: every word must occur, as a beginning of a word; "quotes" match exactly."""
    terms = []
    for phrase, word in _QUERY_RE.findall(
        text.replace("\0", " ").replace("ё", "е").replace("Ё", "Е")
    ):
        if word:
            terms.append(f'"{word}"*')
        elif re.search(r"\w", phrase):
            terms.append(f'"{phrase}"')
    return " ".join(terms)


def highlight(texts: Sequence[str], expression: str) -> list[str]:
    """The searchable form of each text, with marks around the matches.

    This happens in a small index of its own. On the real one, FTS5 would evaluate the whole
    query again for each text, which takes seconds for a common word.
    """
    db = sqlite3.connect(":memory:")
    try:
        db.execute(f"CREATE VIRTUAL TABLE t USING fts5(text, tokenize='{TOKENIZER}')")
        db.executemany(
            "INSERT INTO t(rowid, text) VALUES(?, ?)",
            [(i, text.replace("ё", "е").replace("Ё", "Е")) for i, text in enumerate(texts)],
        )
        query = "SELECT rowid, highlight(t, 0, ?, ?) FROM t WHERE t MATCH ?"
        found = dict(db.execute(query, (_MARK_ON, _MARK_OFF, expression)).fetchall())
    finally:
        db.close()
    return [found.get(i, text) for i, text in enumerate(texts)]


def snippet(text: str, marked: str) -> list[tuple[str, bool]]:
    """Parts of ``text`` around the first match, with a flag for the matches.

    ``marked`` is the searchable form with marks. It has the same length as the original
    apart from the marks, so positions carry over.
    """
    spans: list[tuple[int, int]] = []
    position = 0
    for number, piece in enumerate(re.split(f"[{_MARK_ON}{_MARK_OFF}]", marked)):
        if number % 2:
            spans.append((position, position + len(piece)))
        position += len(piece)
    first = spans[0][0] if spans else 0
    start = max(0, first - _SNIPPET_CHARS // 3)
    if start:
        space = text.find(" ", start, first)
        start = space + 1 if space >= 0 else start
    end = min(len(text), start + _SNIPPET_CHARS)
    parts: list[tuple[str, bool]] = [("…", False)] if start else []
    cursor = start
    for left, right in spans:
        if left >= end:
            break
        parts += [(text[cursor:left], False), (text[left : min(right, end)], True)]
        cursor = min(right, end)
    parts.append((text[cursor:end] + ("…" if end < len(text) else ""), False))
    return [part for part in parts if part[0]]


# -- queries ----------------------------------------------------------------------------


class Queries:
    """Queries on one connection."""

    def __init__(self, catalog: Catalog, tz: tzinfo) -> None:
        self.catalog = catalog
        self.db = catalog.db
        self.tz = tz

    # -- shapes -------------------------------------------------------------------------

    def _when(self, ts: int, ts_text: str | None) -> dict[str, Any]:
        if not ts:
            return {"date": None, "time": ts_text or ""}
        moment = datetime.fromtimestamp(ts, self.tz)
        return {"date": moment.date().isoformat(), "time": f"{moment:%H:%M}"}

    def _attachment(self, row: sqlite3.Row, day: str | None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": row["att_id"],
            "ord": row["ord"],
            "type": row["type"],
            "category": row["category"],
            "status": row["status"] or "pending",
            "link": link(row["url"], row["url_kind"], row["detail"] or ""),
            "file": None,
            "reason": None,
        }
        if row["sha256"] is None:
            out["reason"] = reason(
                row["status"], row["category"], row["detail"] or "", row["http_status"]
            )
            return out
        sha, ext = row["sha256"], row["ext"]
        kind = media_kind(ext, row["media_type"])
        out["file"] = {
            "kind": kind,
            "size": row["size"],
            "ext": ext,
            "name": "_".join(filter(None, (row["category"], day, sha[:8]))) + f".{ext}",
            "url": f"media/{sha}",
            "thumb": f"thumb/{sha}" if kind == "photo" else None,
        }
        return out

    def _message(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["msg_id"],
            "sender_id": row["sender_id"],
            "sender": row["sender_name"],
            "own": bool(row["is_self"]),
            **self._when(row["ts"], row["ts_text"]),
        }

    # -- chats --------------------------------------------------------------------------

    def ping(self) -> None:
        self.db.execute("SELECT 1 FROM conversations LIMIT 1").fetchone()

    def chats(self) -> list[dict[str, Any]]:
        """All chats, the most recent first."""
        messages = {
            r[0]: (r[1], r[2])
            for r in self.db.execute(
                "SELECT peer_id, COUNT(*), MAX(ts) FROM messages GROUP BY peer_id"
            )
        }
        media = dict(
            self.db.execute(
                "SELECT a.peer_id, COUNT(*) FROM results r JOIN attachments a"
                " ON a.att_id = r.att_id WHERE r.status = 'verified' GROUP BY a.peer_id"
            ).fetchall()
        )
        chats = []
        for peer, title, kind in self.catalog.conversations():
            count, last = messages.get(peer, (0, 0))
            chats.append(
                {
                    "id": peer,
                    "title": title,
                    "kind": kind,
                    "messages": count,
                    "media": media.get(peer, 0),
                    "last_ts": last or 0,
                    "last_date": self._when(last, None)["date"] if last else None,
                }
            )
        return sorted(chats, key=lambda c: (-c["last_ts"], c["id"]))

    def _require_chat(self, peer: int) -> None:
        query = "SELECT 1 FROM conversations WHERE peer_id = ?"
        if self.db.execute(query, (peer,)).fetchone() is None:
            raise NotFoundError("no such chat")

    # -- messages -----------------------------------------------------------------------

    def _key(self, peer: int, msg_id: str) -> tuple[int, int, str]:
        row = self.db.execute(
            "SELECT ts, seq, msg_id FROM messages WHERE peer_id = ? AND msg_id = ?",
            (peer, msg_id),
        ).fetchone()
        if row is None:
            raise NotFoundError("no such message")
        return row[0], row[1], row[2]

    def _older(self, peer: int, key: tuple[int, int, str] | None, limit: int) -> list[sqlite3.Row]:
        """Messages before ``key`` (None: from the end), newest first."""
        where, params = ("AND (m.ts, m.seq, m.msg_id) < (?, ?, ?)", key) if key else ("", ())
        return self.db.execute(
            f"SELECT {_MESSAGE} FROM messages m WHERE m.peer_id = ? {where}"
            " ORDER BY m.ts DESC, m.seq DESC, m.msg_id DESC LIMIT ?",
            (peer, *params, limit),
        ).fetchall()

    def _newer(
        self, peer: int, key: tuple[int, int, str], limit: int, *, inclusive: bool = False
    ) -> list[sqlite3.Row]:
        """Messages after ``key``, oldest first."""
        return self.db.execute(
            f"SELECT {_MESSAGE} FROM messages m WHERE m.peer_id = ?"
            f" AND (m.ts, m.seq, m.msg_id) {'>=' if inclusive else '>'} (?, ?, ?)"
            " ORDER BY m.ts, m.seq, m.msg_id LIMIT ?",
            (peer, *key, limit),
        ).fetchall()

    def messages(
        self,
        peer: int,
        limit: int,
        *,
        before: str | None = None,
        after: str | None = None,
        around: str | None = None,
        day: date | None = None,
    ) -> dict[str, Any]:
        """One page in chronological order; without a position, the end of the chat."""
        self._require_chat(peer)
        limit = max(1, min(limit, MAX_PAGE))
        if after is not None:
            rows = self._newer(peer, self._key(peer, after), limit + 1)
            older, newer, rows = True, len(rows) > limit, rows[:limit]
        elif around is not None or day is not None:
            if around is not None:
                key = self._key(peer, around)
            else:
                assert day is not None  # noqa: S101
                key = (int(datetime.combine(day, time(), self.tz).timestamp()), -1, "")
            head = max(1, limit // 3)
            past = self._older(peer, key, head + 1)
            future = self._newer(peer, key, limit - head + 1, inclusive=True)
            older, newer = len(past) > head, len(future) > limit - head
            rows = [*reversed(past[:head]), *future[: limit - head]]
        else:
            key_or_end = self._key(peer, before) if before is not None else None
            rows = self._older(peer, key_or_end, limit + 1)
            older, newer = len(rows) > limit, before is not None
            rows = rows[:limit][::-1]
        page: dict[str, Any] = {
            "messages": self._with_contents(peer, rows),
            "older": older,
            "newer": newer,
        }
        if day is not None:  # where to scroll to
            page["target"] = future[0]["msg_id"] if future else None
        return page

    def _with_contents(self, peer: int, rows: Sequence[sqlite3.Row]) -> list[dict[str, Any]]:
        ids = [r["msg_id"] for r in rows]
        marks = ",".join("?" * len(ids))
        texts = dict(
            self.db.execute(
                f"SELECT msg_id, text FROM message_text WHERE peer_id = ? AND msg_id IN ({marks})",
                (peer, *ids),
            ).fetchall()
        )
        attachments: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for row in self.db.execute(
            f"SELECT {_ATTACHMENT} FROM attachments a {_FILES}"
            f" WHERE a.peer_id = ? AND a.msg_id IN ({marks}) ORDER BY a.msg_id, a.ord",
            (peer, *ids),
        ):
            attachments[row["msg_id"]].append(row)
        out = []
        for row in rows:
            message = self._message(row)
            message["text"] = texts.get(row["msg_id"], "")
            message["attachments"] = [
                self._attachment(a, message["date"]) for a in attachments[row["msg_id"]]
            ]
            out.append(message)
        return out

    # -- gallery ------------------------------------------------------------------------

    def media(
        self,
        peer: int,
        limit: int,
        *,
        kinds: Sequence[str] = ("photo", "video"),
        before: int | None = None,
        after: int | None = None,
    ) -> dict[str, Any]:
        """Stored photos and videos of a chat, newest first."""
        self._require_chat(peer)
        limit = max(1, min(limit, MAX_PAGE))
        where = " OR ".join(_KIND_SQL[k] for k in kinds)
        params: list[Any] = [peer]
        cursor = after if after is not None else before
        position = ""
        if cursor is not None:
            key = self.db.execute(
                "SELECT m.ts, m.seq, m.msg_id, a.ord FROM attachments a JOIN messages m"
                " ON m.peer_id = a.peer_id AND m.msg_id = a.msg_id"
                " WHERE a.att_id = ? AND a.peer_id = ?",
                (cursor, peer),
            ).fetchone()
            if key is None:
                raise NotFoundError("no such attachment")
            compare = ">" if after is not None else "<"
            # The first condition lets SQLite start at the right place of the index.
            position = (
                f" AND (m.ts, m.seq, m.msg_id) {compare}= (?, ?, ?)"
                f" AND (m.ts, m.seq, m.msg_id, a.ord) {compare} (?, ?, ?, ?)"
            )
            params += [*key[:3], *key]
        order = "ASC" if after is not None else "DESC"
        # CROSS JOIN fixes the order of the loops: messages first, which are read in order.
        # With a plain JOIN anywhere, SQLite may start from all results of the catalog.
        rows = self.db.execute(
            f"SELECT {_ATTACHMENT}, m.sender_id, m.sender_name, m.is_self, m.ts, m.ts_text"
            " FROM messages m CROSS JOIN attachments a"
            " ON a.peer_id = m.peer_id AND a.msg_id = m.msg_id"
            " CROSS JOIN results r ON r.att_id = a.att_id AND r.status = 'verified'"
            " CROSS JOIN files f ON f.sha256 = r.sha256"
            f" WHERE m.peer_id = ? {position} AND ({where})"
            f" ORDER BY m.ts {order}, m.seq {order}, m.msg_id {order}, a.ord {order} LIMIT ?",
            (*params, limit + 1),
        ).fetchall()
        more, rows = len(rows) > limit, rows[:limit]
        if after is not None:
            rows.reverse()
        items = []
        for row in rows:
            message = self._message(row)
            items.append({**self._attachment(row, message["date"]), "message": message})
        return {"items": items, "more": more}

    # -- search -------------------------------------------------------------------------

    def search(
        self, text: str, limit: int = SEARCH_PAGE, *, chat: int | None = None,
        before: int | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        """Messages with all words, newest first."""
        expression = search_expression(text)
        if not expression:
            return {"results": [], "next": None}
        limit = max(1, min(limit, MAX_PAGE))
        clauses, params = ["message_fts MATCH ?"], [expression]
        extra: list[Any] = []
        if chat is not None:
            clauses.append("t.peer_id = ?")
            extra.append(chat)
        if before is not None:
            clauses.append(
                "(m.ts, t.id) < (SELECT m2.ts, t2.id FROM message_text t2 JOIN messages m2"
                " ON m2.peer_id = t2.peer_id AND m2.msg_id = t2.msg_id WHERE t2.id = ?)"
            )
            extra.append(before)
        rows = self.db.execute(
            f"SELECT t.id, t.peer_id, c.title, c.kind, t.text, {_MESSAGE}"
            " FROM message_fts JOIN message_text t ON t.id = message_fts.rowid"
            " JOIN messages m ON m.peer_id = t.peer_id AND m.msg_id = t.msg_id"
            " JOIN conversations c ON c.peer_id = t.peer_id"
            f" WHERE {' AND '.join(clauses)} ORDER BY m.ts DESC, t.id DESC LIMIT ?",
            (*params, *extra, limit + 1),
        ).fetchall()
        more, rows = len(rows) > limit, rows[:limit]
        marked = highlight([r["text"] for r in rows], expression)
        results = [
            {
                "chat": {"id": r["peer_id"], "title": r["title"], "kind": r["kind"]},
                "message": self._message(r),
                "snippet": snippet(r["text"], text_with_marks),
            }
            for r, text_with_marks in zip(rows, marked, strict=True)
        ]
        return {"results": results, "next": rows[-1]["id"] if more else None}

    # -- overview -----------------------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        """The numbers of `vkbackup report` and `status`, for all chats."""
        everything = ScopeConfig()
        statuses: Counter[str] = Counter()
        categories: dict[str, Counter[str]] = defaultdict(Counter)
        for _kind, category, status, count in self.catalog.status_counts(everything):
            statuses[status] += count
            categories[category]["total"] += count
            categories[category]["stored"] += count if status == Status.VERIFIED else 0
        files, size = self.catalog.unique_totals()
        kinds = Counter(kind for _peer, _title, kind in self.catalog.conversations())
        messages = self.db.execute(
            "SELECT c.kind, COUNT(*) FROM messages m JOIN conversations c"
            " ON c.peer_id = m.peer_id GROUP BY c.kind"
        )
        per_kind = dict(messages.fetchall())
        chats = chat_summary(self.catalog, everything)
        return {
            "totals": self.catalog.totals() | {"files": files, "bytes": size},
            "statuses": dict(statuses.most_common()),
            "categories": [
                {"category": name, "total": c["total"], "stored": c["stored"]}
                for name, c in sorted(categories.items(), key=lambda kv: -kv[1]["total"])
            ],
            "kinds": [
                {"kind": kind, "chats": n, "messages": per_kind.get(kind, 0)}
                for kind, n in kinds.most_common()
            ],
            "chats": sorted(chats, key=lambda c: (-c["bytes"], -c["attachments"]))[:30],
        }

    # -- files --------------------------------------------------------------------------

    def file(self, sha256: str, primary: str, enriched: str) -> MediaFile:
        """Where a file is. Rows of the given backends are preferred.

        Rows of others still help: a backup that is mounted elsewhere, for example in a
        container, has a new identity but the same relative paths.
        """
        row = self.db.execute(
            "SELECT size, ext, media_type FROM files WHERE sha256 = ?", (sha256,)
        ).fetchone()
        if row is None:
            raise NotFoundError("no such file")
        original = self.db.execute(
            "SELECT path FROM stored WHERE sha256 = ? ORDER BY backend = ? DESC LIMIT 1",
            (sha256, primary),
        ).fetchone()
        copy = self.db.execute(
            "SELECT path, content_sha256 FROM enriched WHERE sha256 = ?"
            " ORDER BY backend = ? DESC, path LIMIT 1",
            (sha256, enriched),
        ).fetchone()
        return MediaFile(
            sha256, row[0], row[1], row[2],
            original[0] if original else None,
            copy[0] if copy else None,
            copy[1] if copy else None,
        )  # fmt: skip
