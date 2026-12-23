"""Path templates, file name sanitizing and the enriched folder layout."""

from __future__ import annotations

import re
import string
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from vkbackup.errors import ConfigError
from vkbackup.models import Occurrence

PERSONAL_FOLDER = "DMs and Saved Messages"
ORIGINAL_VARS = frozenset({"sha256", "sha2", "sha8", "ext"})
ENRICHED_VARS = ORIGINAL_VARS | {
    "chat_group", "chat_kind", "chat_title", "chat_id", "year", "month", "date",
    "sender_name", "msg_id", "ord",
}  # fmt: skip

MAX_CHARS = 100
_MAX_DIR_BYTES = 240  # most file systems allow 255 bytes per component
_MAX_FILE_BYTES = 180  # leaves room for the collision suffix
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?")


def sanitize(text: str, limit: int = MAX_CHARS, fallback: str = "untitled") -> str:
    """Make ``text`` safe as one path component on Linux, macOS, Windows and WebDAV."""
    clean = _BAD_CHARS.sub("_", unicodedata.normalize("NFC", text)).strip(" .")
    clean = clean[:limit].rstrip(" .") or fallback
    return f"_{clean}" if _RESERVED.fullmatch(clean) else clean


def path_key(path: str) -> str:
    """Comparison key: paths that differ only by case collide on macOS and Windows."""
    return unicodedata.normalize("NFC", path).casefold()


@dataclass(frozen=True, slots=True)
class Label:
    """Free text that may be shortened; ``suffix`` always survives."""

    text: str
    suffix: str = ""

    def render(self, limit: int = MAX_CHARS) -> str:
        return sanitize(self.text, max(1, limit - len(self.suffix))) + self.suffix


class Template:
    """A validated path template such as ``{chat_group}/{sha256}.{ext}``."""

    def __init__(self, text: str, allowed: frozenset[str], where: str = "template") -> None:
        self.text = text
        self._parts: list[list[tuple[str, str | None]]] = []
        self.fields: set[str] = set()
        for part in text.split("/"):
            if part in ("", ".", "..") or "\\" in part:
                raise ConfigError(f"{where}: must be a relative path without empty or '..' parts")
            try:
                parsed = list(string.Formatter().parse(part))
            except ValueError as exc:
                raise ConfigError(f"{where}: {exc}") from exc
            tokens: list[tuple[str, str | None]] = []
            for literal, name, spec, conversion in parsed:
                if name is not None and (name not in allowed or spec or conversion):
                    raise ConfigError(
                        f"{where}: unknown variable {{{name}}}; use {', '.join(sorted(allowed))}"
                    )
                tokens.append((literal, name))
                if name:
                    self.fields.add(name)
            self._parts.append(tokens)
        if not text.endswith(".{ext}"):
            raise ConfigError(f"{where}: must end with .{{ext}}")

    def render(self, values: Mapping[str, str | Label]) -> str:
        last = len(self._parts) - 1
        return "/".join(
            self._component(tokens, values, _MAX_FILE_BYTES if i == last else _MAX_DIR_BYTES)
            for i, tokens in enumerate(self._parts)
        )

    @staticmethod
    def _component(
        tokens: list[tuple[str, str | None]], values: Mapping[str, str | Label], max_bytes: int
    ) -> str:
        out = ""
        for limit in (MAX_CHARS, 80, 60, 40, 20, 10):
            out = ""
            for literal, name in tokens:
                out += literal
                if name is not None:
                    value = values[name]
                    out += value.render(limit) if isinstance(value, Label) else value
            out = sanitize(out, limit=1000)
            if len(out.encode()) <= max_bytes:
                break
        return out


def hash_values(sha256: str, ext: str) -> dict[str, str | Label]:
    return {"sha256": sha256, "sha2": sha256[:2], "sha8": sha256[:8], "ext": ext}


class ChatLabels:
    """Folder names per chat; duplicate titles are told apart by the chat id."""

    def __init__(self, chats: Iterable[tuple[int, str, str]]) -> None:
        rows = [(peer, title.strip() or f"chat {peer}", kind) for peer, title, kind in chats]
        self.titles = self._unique([(p, t) for p, t, _ in rows], Counter())
        shared = [(p, t) for p, t, kind in rows if kind not in ("dm", "self")]
        self.groups = self._unique(shared, Counter({path_key(PERSONAL_FOLDER): 1}))

    @staticmethod
    def _unique(rows: list[tuple[int, str]], taken: Counter[str]) -> dict[int, Label]:
        taken.update(path_key(sanitize(title)) for _, title in rows)
        return {
            peer: Label(title, f" ({peer})" if taken[path_key(sanitize(title))] > 1 else "")
            for peer, title in rows
        }


class EnrichedLayout:
    """Where enriched copies belong, according to the template."""

    def __init__(self, template: Template, labels: ChatLabels, prefix: str) -> None:
        self.template = template
        self.labels = labels
        self.prefix = prefix

    def path(self, occ: Occurrence, ext: str) -> str:
        day = (occ.ts_iso or "")[:10]
        values = hash_values(occ.sha256, ext)
        values.update(
            chat_group=self.labels.groups.get(occ.peer_id, Label(PERSONAL_FOLDER)),
            chat_kind=occ.chat_kind,
            chat_title=self.labels.titles.get(occ.peer_id, Label(occ.chat_title)),
            chat_id=str(occ.peer_id),
            year=day[:4] or "unknown",
            month=day[5:7] or "unknown",
            date=day or "unknown",
            sender_name=Label(occ.sender_name or "unknown"),
            msg_id=sanitize(occ.msg_id),
            ord=str(occ.ord),
        )
        rel = self.template.render(values)
        return f"{self.prefix}/{rel}" if self.prefix else rel

    def candidates(self, occurrences: Iterable[Occurrence], ext: str) -> list[str]:
        """One path per chat (its earliest occurrence), without duplicates."""
        paths: dict[str, str] = {}
        seen: set[int] = set()
        for occ in occurrences:
            if occ.peer_id not in seen:
                seen.add(occ.peer_id)
                path = self.path(occ, ext)
                paths.setdefault(path_key(path), path)
        return list(paths.values())


def with_hash_suffix(path: str, sha256: str) -> str:
    stem, dot, ext = path.rpartition(".")
    return f"{stem}_{sha256}{dot}{ext}"


def resolve_collisions(
    wanted: Mapping[str, list[str]], placed: Mapping[str, str]
) -> dict[str, list[str]]:
    """Give every path to exactly one file.

    ``wanted`` maps sha256 to candidate paths, ``placed`` maps path keys to the sha256
    already there (``""`` for a file this tool did not write). The current occupant keeps
    its path, so the layout is stable between runs; the others get a hash suffix.
    """
    claims: dict[str, list[str]] = defaultdict(list)
    for sha, paths in wanted.items():
        for path in paths:
            claims[path_key(path)].append(sha)
    owner = {key: placed.get(key, min(shas)) for key, shas in claims.items()}
    return {
        sha: [p if owner[path_key(p)] == sha else with_hash_suffix(p, sha) for p in paths]
        for sha, paths in wanted.items()
    }


@dataclass(frozen=True, slots=True)
class Action:
    kind: str  # "copy" or "move"
    sha256: str
    src: str
    dst: str


@dataclass(slots=True)
class Plan:
    actions: list[Action] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # sha256 without any enriched copy
    conflicts: list[str] = field(default_factory=list)  # target taken by another file
    extra: list[str] = field(default_factory=list)  # copies the template does not ask for


def plan_layout(
    want: Mapping[str, list[str]], have: Mapping[str, list[str]], occupied: Iterable[str]
) -> Plan:
    """Copies and moves that turn ``have`` into ``want``. Never plans a deletion."""
    plan = Plan()
    taken = {path_key(p) for p in occupied}
    for sha in sorted(want):
        present = {path_key(p): p for p in have.get(sha, [])}
        if not present:
            plan.missing.append(sha)
            continue
        target = {path_key(p): p for p in want[sha]}
        todo = []
        for key in sorted(target.keys() - present.keys()):
            if key in taken:
                plan.conflicts.append(target[key])
            else:
                todo.append(target[key])
        stale = [present[k] for k in sorted(present.keys() - target.keys())]
        source = present[min(present)]
        n_moves = min(len(stale), len(todo))
        copies, moves = todo[: len(todo) - n_moves], todo[len(todo) - n_moves :]
        plan.actions += [Action("copy", sha, source, dst) for dst in copies]
        plan.actions += [
            Action("move", sha, src, dst) for src, dst in zip(stale, moves, strict=False)
        ]
        plan.extra += stale[n_moves:]
    return plan
