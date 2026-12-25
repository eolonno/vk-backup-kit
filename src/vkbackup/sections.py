"""The pages of an export next to the chats: profile, friends, gifts, comments, likes and so on."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC
from typing import Any, Literal

from vkbackup.errors import BadExportError
from vkbackup.export import VkExport, body_text, line_text, parse_timestamp, person_id

State = Literal["section", "chats", "index", "skipped", "unknown"]


@dataclass(frozen=True, slots=True)
class Entry:
    """One line of a section. The parts that a section does not have are empty."""

    section: str
    group: str = ""  # the number of an album or photo, or the kind of a like or bookmark
    album: str = ""  # its title, which can change
    person_id: int | None = None  # negative for a community
    title: str = ""
    text: str | None = ""  # None: left out because of `export.index_text`
    url: str = ""
    picture: str = ""
    ts_iso: str | None = None
    date_text: str = ""  # as written; does not depend on the time zone
    extra: str = ""
    attachments: tuple[tuple[str, str], ...] = ()  # description and link
    hidden: bool = False  # left out on purpose; only the title says what it was


@dataclass(frozen=True, slots=True)
class Place:
    state: State
    section: str = ""
    group: str = ""


#: A named group ``group`` says what the entries of one file have in common.
_SECTIONS = {
    "profile": r"profile/page-info\.html",
    "names": r"profile/name-changes\.html",
    "friends": r"profile/friends\d+\.html",
    "requests": r"profile/friends-requests\d+\.html",
    "idols": r"profile/friends-idols\d+\.html",
    "subscriptions": r"profile/subscriptions\d+\.html",
    "gifts": r"profile/gifts\.html",
    "stories": r"profile/stories\.html",
    "documents": r"profile/documents\.html",
    "comments": r"comments/comments\d*\.html",
    "likes": r"likes/(?P<group>\w+)/likes\d+\.html",
    "photos": r"photos/photo-albums/(?P<group>-?\w+)\.html",
    "photo_comments": r"photos/photo-comments/(?P<group>-?\w+)/comments\d+\.html",
    "videos": r"video/video-albums/(?P<group>-?\w+)\.html",
    "music": r"audio/audio-albums/(?P<group>-?\w+)/audios\d+\.html",
    "bookmarks": r"bookmarks/(?P<group>\w+)/bookmarks\d+\.html",
    "apps": r"apps/installed-apps\.html",
    "wall": r"wall/wall\d+\.html",
}
#: These only lead to other pages.
_INDEX = (
    r"index\.html|style\.css|messages/index-messages\.html|likes/likes\.html"
    r"|bookmarks/bookmarks\.html|photos/photo-albums\.html|video/video-albums\.html"
    r"|audio/audio-albums\.html"
)
#: Left out on purpose: contact data, money, and what VK keeps for itself. Each file by its name, so
#: that a new one is noticed.
_SKIPPED = (
    r"payments/(?:cards-info|money-transfer|(?:payments|votes|app-votes)-history"
    r"|payments-subscriptions)\.html"
    r"|ads/(?:geo-points|interests|offices|retargeting)\.html"
    r"|sessions/sessions\d+\.html|verification/verification\.html"
    r"|other/(?:bans|support|external-contacts)\.html"
    r"|other/external-contacts/archive_external_contacts_\w+\.html"
    r"|profile/(?:phone-changes|email-changes|blacklist)\.html"
)
#: Fields of the profile that may be shown. All others can be contact data, so only their label is
#: kept. The labels are in the language of the account.
_PROFILE = frozenset(
    {
        "about me",
        "activities",
        "birthday",
        "children",
        "city",
        "company",
        "country",
        "facebook",
        "favorite books",
        "favorite games",
        "favorite movies",
        "favorite music",
        "favorite quotes",
        "favorite tv shows",
        "full name",
        "gender",
        "grandchildren",
        "grandparents",
        "hobbies",
        "hometown",
        "important in others",
        "inspired by",
        "instagram",
        "interests",
        "languages",
        "livejournal",
        "military service",
        "parents",
        "personal priority",
        "photo",
        "political views",
        "registration date",
        "relationship",
        "religion",
        "school",
        "siblings",
        "status message",
        "twitter",
        "university",
        "views on alcohol",
        "views on smoking",
        "website",
        "world view",
        "бабушки и дедушки",
        "братья и сестры",
        "братья и сёстры",
        "вдохновляют",
        "веб-сайт",
        "внуки",
        "военная служба",
        "войсковая часть",
        "вуз",
        "главное в жизни",
        "главное в людях",
        "город",
        "дата регистрации",
        "дата рождения",
        "день рождения",
        "дети",
        "деятельность",
        "интересы",
        "компания",
        "любимая музыка",
        "любимые игры",
        "любимые книги",
        "любимые телешоу",
        "любимые фильмы",
        "любимые цитаты",
        "место работы",
        "мировоззрение",
        "о себе",
        "отношение к алкоголю",
        "отношение к курению",
        "пол",
        "политические предпочтения",
        "полное имя",
        "родители",
        "родной город",
        "сайт",
        "семейное положение",
        "статус",
        "страна",
        "университет",
        "фото",
        "фотография",
        "школа",
        "языки",
    }
)
#: Contact fields that VK is known to have. Any other label can be a value itself and is not kept.
_CONTACT = frozenset(
    {
        "alt. phone",
        "email",
        "linked device",
        "mobile",
        "phone number",
        "skype",
        "доп. телефон",
        "мобильный телефон",
        "номер телефона",
        "привязанное устройство",
        "телефон",
        "электронная почта",
    }
)
#: How far from the end of a text its date is looked for.
_DATE_WITHIN = 200
_VK_RE = re.compile(r"^(?:https?://)?(?:m\.)?vk\.(?:com|ru)/")
_ALBUM_RE = re.compile(r"^(?:photo|video|audio)-albums/(-?\w+)(?:/audios\d+)?\.html$")
_ALBUM_LISTS = {
    "photos": "photos/photo-albums.html",
    "videos": "video/video-albums.html",
    "music": "audio/audio-albums.html",
}


def place(name: str) -> Place:
    """Where a file of the export belongs. No file is left out without a word."""
    for section, pattern in _SECTIONS.items():
        if match := re.fullmatch(pattern, name):
            return Place("section", section, match.groupdict().get("group") or "")
    if re.fullmatch(r"messages/-?\d+/messages\d+\.html", name):
        return Place("chats")
    if re.fullmatch(_INDEX, name):
        return Place("index")
    return Place("skipped" if re.fullmatch(_SKIPPED, name) else "unknown")


#: Of an account, there is one entry for each person here.
_PEOPLE = ("friends", "requests", "idols", "subscriptions")
#: Sections with texts that people wrote, which `export.index_text = false` leaves out.
TEXTS = ("gifts", "comments", "photos", "photo_comments", "wall")


def entry_key(entry: Entry) -> str:
    """The same for an entry in every archive of an account, whatever else about it changes.

    This alone is not unique: entries can be equal or differ only in the texts that people wrote.
    Those are not part of it, because a short one could be guessed from its hash. A person who was
    deleted in between gives another entry: better twice than one in place of another.
    """
    parts: tuple[object, ...]
    if entry.section == "profile":
        parts = (entry.title,)
    elif entry.section in _PEOPLE and entry.person_id is not None:
        parts = (entry.person_id,)
    elif entry.url:
        parts = (entry.group, _VK_RE.sub("vk/", entry.url))  # vk.com or vk.ru
    else:
        who = entry.title if entry.person_id is None else entry.person_id
        text = "" if entry.section in TEXTS else entry.text
        # The date depends neither on the language of the account nor on the time zone.
        written, moment = parse_timestamp(entry.date_text, UTC)
        parts = (entry.group, who, moment or written or "", entry.extra, text)
    data = json.dumps([len(parts), *parts])
    return hashlib.sha256(data.encode()).hexdigest()[:32]


def page_order(name: str) -> list[tuple[int, str]]:
    """Sorts page 50 before page 100."""
    parts = re.split(r"([0-9]+)", name)
    return [(len(part) if part.isdigit() else 0, part) for part in parts]


class _Item:
    """One entry of a page: up to four main parts, and small ones below."""

    def __init__(self, node: Any) -> None:
        self.node = node
        self.mains = node.xpath('./div[@class="item__main"]')
        self.smalls = node.xpath('./div[@class="item__tertiary"]')

    def main(self, number: int) -> str:
        return body_text(self.mains[number]) if number < len(self.mains) else ""

    def link(self, number: int = 0) -> Any:
        """The first link in a main part."""
        if not -len(self.mains) <= number < len(self.mains):
            return None
        return self.mains[number].find(".//a[@href]")

    def notes(self) -> str:
        return "\n".join(text for part in self.smalls if (text := line_text(part)))

    def picture(self) -> str:
        """In the first part. Images in the others are emoji."""
        image = self.mains[0].find(".//img[@src]") if self.mains else None
        return _src(image)

    def attachments(self) -> tuple[tuple[str, str], ...]:
        found = []
        for part in self.node.xpath('.//div[@class="attachment"]'):
            about = part.find('.//div[@class="attachment__description"]')
            found.append(
                ("" if about is None else line_text(about), _url(part.find(".//a[@href]")))
            )
        return tuple(found)


def _url(link: Any) -> str:
    return "" if link is None else link.get("href").strip()


def _src(image: Any) -> str:
    return "" if image is None else image.get("src").strip()


def _link_title(link: Any) -> str:
    """The text of a link, unless it is only the address again."""
    text = line_text(link)
    return "" if _VK_RE.sub("", text) == _VK_RE.sub("", _url(link)) else text


def _person(link: Any) -> dict[str, Any]:
    return {"person_id": person_id(_url(link)), "title": line_text(link)}


class Sections:
    """Reads the sections of an export, one page at a time."""

    def __init__(self, export: VkExport) -> None:
        self.export = export
        self._albums: dict[str, dict[str, str]] = {}

    def entries(self, name: str) -> list[Entry]:
        where = place(name)
        if where.state != "section":
            raise ValueError("not a section")
        album = ""
        if where.section in _ALBUM_LISTS:
            album = self._album_titles(where.section).get(where.group, "")
        read = _READERS[where.section]
        found = []
        for node in self.export.items(name):
            parts = read(self, _Item(node))
            found.append(Entry(where.section, where.group, album, **parts))
        return found

    def _album_titles(self, section: str) -> dict[str, str]:
        if section not in self._albums:
            titles = self._albums[section] = {}
            try:
                items = self.export.items(_ALBUM_LISTS[section])
            except (KeyError, BadExportError, PermissionError):
                items = []  # the entries matter more than their titles
            for item in items:
                link = item.find(".//a[@href]")
                match = _ALBUM_RE.match(_url(link))
                if match and line_text(link):
                    titles.setdefault(match[1], line_text(link))
        return self._albums[section]

    def _date(self, text: str | None) -> dict[str, Any]:
        text = " ".join((text or "").split())
        found, moment = parse_timestamp(text, self.export.tz)
        # Without the text around it, such as a number of comments, which can change.
        return {"ts_iso": moment, "date_text": found or text}

    def _below(self, item: _Item) -> dict[str, Any]:
        """The date at the end of most entries."""
        return self._date(line_text(item.smalls[-1])) if item.smalls else {}

    def _signed(self, part: Any) -> dict[str, Any]:
        """A person with a date behind the name, which can be anything."""
        if part is None:
            return {}
        link = part.find(".//a[@href]")
        if link is not None:
            behind = []
            node = link
            while node is not part:
                behind.append(node.tail or "")
                for other in node.itersiblings():
                    # A comment is no element and has no text.
                    text = line_text(other) if isinstance(other.tag, str) else ""
                    behind += [text, other.tail or ""]
                node = node.getparent()
            return {**_person(link), **self._date(" ".join(behind))}
        text = line_text(part)
        date, rest = "", text[-_DATE_WITHIN:]
        while found := parse_timestamp(rest, self.export.tz)[0]:  # the last one
            date, rest = found, rest.partition(found)[2]
        before, _, after = text.rpartition(date) if date else (text, "", "")
        return {"title": f"{before.strip()} {after.strip()}".strip(), **self._date(date)}

    # -- one reader per kind of page ----------------------------------------------------

    def _profile(self, item: _Item) -> dict[str, Any]:
        labels = [line_text(part) for part in item.smalls]
        label = labels[0] if labels else ""
        nodes = (node for node in item.node.iter() if isinstance(node.tag, str))
        texts = (line_text(node).rstrip(": ") for node in nodes)
        known = next((text for text in texts if text.lower() in _CONTACT), "")
        # With a second label, the value can belong to that one.
        if known or len(labels) != 1 or label.lower() not in _PROFILE:
            return {"title": known, "hidden": True}
        values = item.node.xpath("./div[not(@class)]")
        text = "\n".join(text for value in values if (text := body_text(value)))
        return {"title": label, "text": text, "picture": _src(item.node.find("./img[@src]"))}

    def _names(self, item: _Item) -> dict[str, Any]:
        return {"text": item.main(0), **self._below(item)}

    def _people(self, item: _Item) -> dict[str, Any]:
        return {**self._person(item), **self._below(item)}

    def _subscriptions(self, item: _Item) -> dict[str, Any]:
        return {**self._person(item), "extra": item.notes()}

    def _person(self, item: _Item) -> dict[str, Any]:
        link = item.link()
        if link is None:  # deleted
            return {"title": item.main(0)}
        return {**_person(link), "url": _url(link)}

    def _gifts(self, item: _Item) -> dict[str, Any]:
        sender = self._signed(item.smalls[-1] if item.smalls else None)
        return {**sender, "text": item.main(1), "picture": item.picture()}

    def _links(self, item: _Item) -> dict[str, Any]:
        link = item.link()
        title = item.main(0) if link is None else _link_title(link)
        return {"title": title, "url": _url(link), **self._below(item)}

    def _documents(self, item: _Item) -> dict[str, Any]:
        return {**self._links(item), "title": item.main(0)}

    def _comments(self, item: _Item) -> dict[str, Any]:
        texts = list(range(len(item.mains)))
        # The last part is the address, if there is nothing else in it.
        link = item.link(-1)
        if link is not None and line_text(link) == line_text(item.mains[-1]):
            texts.pop()
        else:
            link = None
        return {
            "text": "\n".join(text for n in texts if (text := item.main(n))),
            "url": _url(link),
            "attachments": item.attachments(),
            **self._below(item),
        }

    def _photos(self, item: _Item) -> dict[str, Any]:
        return {**self._links(item), "text": item.main(1), "picture": item.picture()}

    def _photo_comments(self, item: _Item) -> dict[str, Any]:
        author = self._signed(item.mains[0] if item.mains else None)
        return {**author, "text": item.main(1), "attachments": item.attachments()}

    def _videos(self, item: _Item) -> dict[str, Any]:
        return {**self._links(item), "title": item.main(1), "extra": item.main(2)}

    def _music(self, item: _Item) -> dict[str, Any]:
        def part(name: str) -> str:
            found = item.node.xpath(f'.//*[contains(@class, "audio__{name}")]')
            return line_text(found[0]) if found else ""

        return {"title": part("title"), "extra": part("duration")}

    def _apps(self, item: _Item) -> dict[str, Any]:
        url = _url(item.node.find(".//a[@href]"))
        return {"title": item.main(0), "url": url, "extra": item.notes()}


_READERS: dict[str, Callable[[Sections, _Item], dict[str, Any]]] = {
    "profile": Sections._profile,
    "names": Sections._names,
    "friends": Sections._people,
    "requests": Sections._people,
    "idols": Sections._people,
    "subscriptions": Sections._subscriptions,
    "gifts": Sections._gifts,
    "stories": Sections._links,
    "documents": Sections._documents,
    "comments": Sections._comments,
    "likes": Sections._links,
    "photos": Sections._photos,
    "photo_comments": Sections._photo_comments,
    "videos": Sections._videos,
    "music": Sections._music,
    "bookmarks": Sections._links,
    "apps": Sections._apps,
    "wall": Sections._comments,
}
