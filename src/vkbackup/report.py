"""Counts and summaries for `plan`, `status` and `report`."""

from __future__ import annotations

import csv
import io
import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from typing import Any
from urllib.parse import urlsplit

from vkbackup.catalog import ARCHIVE_PAGES, Catalog
from vkbackup.config import Config, ScopeConfig
from vkbackup.models import AttachmentRef, Status
from vkbackup.resolvers import Registry, ResolverContext
from vkbackup.storage import public_name
from vkbackup.throttle import Policy, PoliteClient
from vkbackup.util import human_bytes, human_duration


def table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    """Plain text table; numbers are right-aligned."""
    body = [[str(c) for c in row] for row in rows]
    widths = [max(len(r[i]) for r in [list(headers), *body]) for i in range(len(headers))]
    numeric = [bool(body) and all(r[i].isdigit() for r in body) for i in range(len(headers))]

    def line(cells: Sequence[str]) -> str:
        parts = (
            c.rjust(w) if n else c.ljust(w) for c, w, n in zip(cells, widths, numeric, strict=True)
        )
        return "  ".join(parts).rstrip()

    return "\n".join([line(headers), line(["-" * w for w in widths]), *map(line, body)])


def _shorten(text: str, limit: int = 40) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def status_text(catalog: Catalog, scope: ScopeConfig, backend: str, enriched: str) -> str:
    counts: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    totals: Counter[str] = Counter()
    for kind, category, status, count in catalog.status_counts(scope):
        counts[kind, category][status] += count
        totals[status] += count
    statuses = [s for s in (*Status, "pending") if totals[s]]
    rows: list[Sequence[object]] = [
        (kind, category, *(c[s] for s in statuses)) for (kind, category), c in counts.items()
    ]
    rows.append(("total", "", *(totals[s] for s in statuses)))
    files, size = catalog.unique_totals()
    lines = [
        table(["chats", "type", *statuses], rows),
        "",
        f"unique files stored: {files} ({human_bytes(size)})",
    ]
    if elsewhere := catalog.count_only_elsewhere(backend):
        lines.append(
            f"note: {elsewhere} files are stored in a different backend than the configured one"
        )
    originals, copies = catalog.storages(), catalog.enriched_storages()
    if names := sorted({*originals, *copies}):
        places = [
            (
                public_name(name),
                originals.get(name, 0),
                copies.get(name, 0),
                "(configured)" if name in (backend, enriched) else "",
            )
            for name in names
        ]
        lines += ["", table(["storage", "originals", "copies", ""], places)]
    if covered := catalog.coverage():
        states: dict[str, list[int]] = defaultdict(list)
        for _name, state, count in covered:
            states[state].append(count)
        pages = [(state, len(found), sum(found)) for state, found in sorted(states.items())]
        lines += ["", table(["other pages", "files", "entries"], pages)]
        lines += [f"{s}: {name}" for name, s, _count in covered if s in ("damaged", "unknown")]
    if runs := catalog.recent_runs():
        lines += ["", table(["run", "command", "started", "status"], [
            (r["run_id"], r["command"], r["started_at"], _shorten(r["status"], 60)) for r in runs
        ])]  # fmt: skip
    return "\n".join(lines)


def _host(url: str | None) -> str:
    try:
        return urlsplit(url or "").hostname or ""
    except ValueError:  # an address that is no address
        return ""


def estimate(
    cfg: Config, catalog: Catalog, retry: bool, kinds: Sequence[str], chats: Sequence[int]
) -> dict[str, int]:
    """Files that `fetch` would ask for without a session, and about how long the pauses take.

    A link counts once, also if it is in many messages. `fetch` can ask more often: a link that
    fails is tried for each of them, and a known file that is missing in the storage again. Reads
    row by row, because this runs in the worker, next to everything else.
    """
    registry = Registry(ResolverContext(cfg, PoliteClient(Policy.anonymous(cfg.fetch)), None))
    seen: set[int] = set()
    hosts: Counter[str] = Counter()
    for ref in catalog.iter_queue(cfg.scope, retry_failed=retry, kinds=kinds, chats=chats):
        link = hash(ref.url or ref.att_id)
        if link in seen or registry.find(ref) is None:
            continue
        seen.add(link)
        if ref.url and catalog.verified_sha_for_url(ref.url):
            continue
        hosts[_host(ref.url)] += 1
    files, busiest = hosts.total(), max(hosts.values(), default=0)
    pace = cfg.fetch.interval_s + cfg.fetch.jitter_s / 2
    seconds = max(files * pace, busiest * cfg.fetch.per_host_interval_s)
    return {"files": files, "seconds": round(seconds)}


def plan_text(
    catalog: Catalog, queue: Sequence[AttachmentRef], registry: Registry, seconds_per_item: float
) -> str:
    """What `fetch` would do with this queue."""
    chats: dict[int, Counter[str]] = defaultdict(Counter)
    offline: Counter[str] = Counter()
    network = 0
    for ref in queue:
        if registry.find(ref):
            chats[ref.peer_id][ref.category] += 1
            network += 1
        else:
            offline[registry.offline_status(ref)[0]] += 1
    names = {peer: (title, kind) for peer, title, kind in catalog.conversations()}
    names[ARCHIVE_PAGES] = ("pages of the archive", "")
    categories = sorted({c for counter in chats.values() for c in counter})
    lines = []
    if chats:
        ordered = sorted(chats.items(), key=lambda kv: -kv[1].total())
        rows = [
            (_shorten(names[peer][0]), names[peer][1], *(c[k] for k in categories))
            for peer, c in ordered
        ]
        lines += [table(["chat", "kind", *categories], rows), ""]
    lines.append(f"to fetch: {network} items")
    if network:
        pace = human_duration(network * seconds_per_item)
        lines.append(f"about {pace} at the configured pace, plus the downloads themselves")
    for status, count in sorted(offline.items()):
        lines.append(f"no request needed: {count} x {status}")
    return "\n".join(lines)


def chat_summary(catalog: Catalog, scope: ScopeConfig) -> list[dict[str, Any]]:
    chats: dict[int, dict[str, Any]] = {}
    for peer, title, kind, status, count in catalog.chat_status_counts(scope):
        chat = chats.setdefault(
            peer, {"chat_id": peer, "title": title, "kind": kind, "attachments": 0, "statuses": {}}
        )
        chat["attachments"] += count
        chat["statuses"][status] = count
    sizes = catalog.chat_bytes(scope)
    for peer, chat in chats.items():
        chat["files"], chat["bytes"] = sizes.get(peer, (0, 0))
    return sorted(chats.values(), key=lambda c: (-c["attachments"], c["chat_id"]))


def report_text(chats: list[dict[str, Any]], fmt: str) -> str:
    if fmt == "json":
        return json.dumps(chats, indent=2, ensure_ascii=False)
    statuses = [str(s) for s in (*Status, "pending")]
    if fmt == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["chat_id", "title", "kind", "attachments", "files", "bytes", *statuses])
        for c in chats:
            title = c["title"]
            if title.startswith(("=", "+", "-", "@")):
                title = f"'{title}"  # spreadsheets would run it as a formula
            head = (c["chat_id"], title, c["kind"], c["attachments"], c["files"], c["bytes"])
            writer.writerow([*head, *(c["statuses"].get(s, 0) for s in statuses)])
        return buffer.getvalue().rstrip("\n")
    used = [s for s in statuses if any(s in c["statuses"] for c in chats)]
    return table(
        ["chat", "kind", "total", *used, "files", "size"],
        [
            (
                _shorten(c["title"]), c["kind"], c["attachments"],
                *(c["statuses"].get(s, 0) for s in used), c["files"], human_bytes(c["bytes"]),
            )
            for c in chats
        ],
    )  # fmt: skip
