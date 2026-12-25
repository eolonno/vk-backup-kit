"""Builds tiny synthetic exports in the format VK uses. All people and ids are invented."""

from __future__ import annotations

import base64
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

OWNER = 1001
ALICE = 2002
TEAM = 2_000_000_001
TIME_CURRENT = 1_700_000_000  # 2023-11-14 22:13:20 UTC
ZIP_TIME = (2023, 11, 15, 1, 13, 20)  # three hours ahead
META = ""  # more HTML for the head of each page, before the real page data


@dataclass
class Msg:
    msg_id: int
    ts: str
    sender: int | None = ALICE  # None: the owner ("You")
    name: str = "Alice Example"
    attachments: list[tuple[str, str | None]] = field(default_factory=list)
    text: str = "text"  # HTML, as VK writes it: escaped, with <br> for line breaks

    def html(self) -> str:
        if self.sender is None:
            header = f"You, at {self.ts}"
        else:
            kind = "id" if self.sender > 0 else "club"
            header = (
                f'<a href="https://vk.com/{kind}{abs(self.sender)}">{self.name}</a>, at {self.ts}'
            )
        parts = []
        for description, url in self.attachments:
            link = f'<a class="attachment__link" href="{url}">{url}</a>' if url else ""
            parts.append(
                '<div class="attachment"><div class="attachment__description">'
                f"{description}</div>{link}</div>"
            )
        return (
            f'<div class="item"><div class="item__main"><div class="message" data-id="{self.msg_id}">'
            f'<div class="message__header">{header}</div><div>{self.text}<div class="kludges">'
            f"{''.join(parts)}</div></div></div></div></div>"
        )


def page(messages: list[Msg]) -> bytes:
    meta = base64.urlsafe_b64encode(
        json.dumps({"user_id": OWNER, "time_current": TIME_CURRENT}).encode()
    )
    html = (
        f'<!DOCTYPE html><html><head><meta charset="windows-1251">{META}'
        f'<meta name="jd" content="{meta.decode().rstrip("=")}"></head><body>'
        f"{''.join(m.html() for m in messages)}</body></html>"
    )
    return html.encode("cp1251", "xmlcharrefreplace")  # emoji are written as &#128512;


def build(
    path: Path, chats: dict[int, tuple[str, list[Msg]]], owner_name: str = "Olga Owner"
) -> Path:
    index = "".join(
        f'<div class="item"><div class="message-peer--id"><a href="{peer}/messages0.html">{title}'
        "</a></div></div>"
        for peer, (title, _) in chats.items()
    )
    profile = (
        '<html><body><div class="item"><div class="item__tertiary">Full name</div>'
        f"<div>{owner_name}</div></div></body></html>"
    )
    files = {
        "messages/index-messages.html": f"<html><body>{index}</body></html>".encode("cp1251"),
        "profile/page-info.html": profile.encode("cp1251"),
    }
    for peer, (_, messages) in chats.items():
        for number in range(0, max(len(messages), 1), 50):
            files[f"messages/{peer}/messages{number}.html"] = page(messages[number : number + 50])
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(zipfile.ZipInfo(name, ZIP_TIME), data)
    return path


def item(*parts: str) -> str:
    return f'<div class="item">{"".join(parts)}</div>'


def main(html: str = "") -> str:
    return f'<div class="item__main">{html}</div>'


def small(html: str = "") -> str:
    return f'<div class="item__tertiary">{html}</div>'


def link(url: str, text: str = "") -> str:
    return f'<a href="{url}">{text or url}</a>'  # VK writes the address itself


_AT = "4 Apr 2022 at 7:05 am"
_VK = "https://vk.ru/"
_PHOTO = "https://sun9-1.userapi.com/a.jpg?size=1&amp;sign=x"
_ATTACHED = (
    '<div class="attachment"><div class="attachment__description">Photo</div>'
    f'<a class="attachment__link" href="{_VK}photo5_6">x</a></div>'
)

#: The pages next to the chats, in the markup of a real archive. File name -> entries.
SECTIONS = {
    "profile/page-info.html": [
        item(small("Photo"), f'<img class="fans_fan_img" src="{_PHOTO}">'),
        item(small("Full name"), "<div>Olga Owner</div>"),
        item(small("School"), "<div><div>Minsk, School № 9</div></div>"),
        item(small("Mobile"), "<div>+375 00 SECRET</div>"),
        item(small("Alt. phone"), "<div>+375 01 SECRET</div>"),
        item(small("Phone number"), "<div>+375 02 SECRET</div>"),
        item(small("Email"), "<div>SECRET@example.org</div>"),
        item(small("Linked device"), "<div>SECRET phone</div>"),
    ],
    "profile/name-changes.html": [item(main("Olga Old to Olga Owner"), small(_AT))],
    "profile/friends0.html": [item(main(link(f"{_VK}id2002", "Alice Example")), small(_AT))],
    "profile/friends-requests0.html": [item(main(link(f"{_VK}id3003", "Bob Example")))],
    "profile/friends-idols0.html": [item(main(link(f"{_VK}id4004", "Star Example")))],
    "profile/subscriptions0.html": [
        item(main(link(f"{_VK}public55", "Cats"))),
        item(main(link(f"{_VK}club56", "Dogs")), small("Closed")),
        item(main(link(f"{_VK}some_name", "Named page"))),
    ],
    "profile/gifts.html": [
        item(
            main(f'<img src="{_VK}images/gift/7/256.png" alt="7">'),
            main("Happy day!<br>- Alice"),
            small(f"{link(f'{_VK}id2002', 'Alice Example')} {_AT}"),
        ),
        item(
            main(f'<img src="{_VK}images/gift/8/256.png" alt="8">'),
            main(),
            small(f"{link(f'{_VK}club56', 'Dogs')} {_AT}"),
        ),
    ],
    "profile/stories.html": [item(main(link(f"{_VK}story1001_1")), small(_AT))],
    "profile/documents.html": [item(main(link(f"{_VK}doc1001_2", "plan.pdf")), small(_AT))],
    "comments/comments.html": [
        item(main("Nice"), main(link(f"{_VK}wall-55_1?reply=2")), small(), small(_AT)),
        item(main(), main(link(f"{_VK}wall-55_1?reply=3")), small(_ATTACHED), small(_AT)),
    ],
    "comments/comments100.html": [
        item(main("Old one"), main(link(f"{_VK}wall2002_1?reply=4")), small(), small(_AT))
    ],
    "likes/likes.html": [item(main(link("photo/likes0.html", "Photos")))],
    "likes/photo/likes0.html": [item(main(link(f"{_VK}photo-55_9")))],
    "likes/wall/likes0.html": [item(main(link(f"{_VK}wall-55_9")))],
    "photos/photo-albums.html": [
        item(main(link("photo-albums/-6.html", "Profile photos"))),
        item(main(link("photo-albums/tagged.html", "Photos of me"))),
    ],
    "photos/photo-albums/-6.html": [
        item(
            main(link(f"{_VK}photo1001_5", f'<img src="{_PHOTO}" alt="1001_5">')),
            main("At the sea"),
            main(link(f"{_VK}photo1001_5")),
            small(),
            small(
                f'<div class="clear_fix">{_AT} <div class="photo__replies fl_r">'
                f"{link('../photo-comments/5/comments0.html', 'Comments (1)')}</div></div>"
            ),
        )
    ],
    "photos/photo-comments/5/comments0.html": [
        item(
            main(f'<div class="reply-header">{link(f"{_VK}id2002", "Alice Example")} {_AT}</div>'),
            main("Wow!"),
            main(),
        )
    ],
    "video/video-albums.html": [item(main(link("video-albums/-2.html", "Uploaded")))],
    "video/video-albums/-2.html": [
        item(
            main(link(f"{_VK}video1001_3", '<div class="video-thumb"></div>')),
            main("My film"),
            main('1:05 <span class="divider">|</span> 9 views'),
            main(link(f"{_VK}video1001_3")),
            small(f'<div class="clear_fix">{_AT} <div class="fl_r"></div></div>'),
        )
    ],
    "audio/audio-albums.html": [
        item(main(f'<div class="albums--link">{link("audio-albums/7/audios0.html", "Mine")}</div>'))
    ],
    "audio/audio-albums/7/audios0.html": [
        item(
            main(
                '<div class="clear_fix audio"><div class="fl_l audio__title">Band — Song</div>'
                '<span class="fl_r audio__duration">3:21</span></div>'
            )
        )
    ],
    "bookmarks/bookmarks.html": [item(main(link("post/bookmarks0.html", "Posts")))],
    "bookmarks/post/bookmarks0.html": [item(main(link(f"{_VK}wall-55_8")), small())],
    "bookmarks/video/bookmarks0.html": [item(main(link(f"{_VK}video-55_7", "A film")), small())],
    "bookmarks/product/bookmarks0.html": [],
    "apps/installed-apps.html": [
        item(
            main("Chess"),
            f'<div class="item__secondary">{link(f"{_VK}app77", "app77")}</div>',
            small("Install date: unknown"),
            small("Access to friends"),
        )
    ],
    "wall/wall0.html": [
        item(
            main(f'<div>Hello<br>wall<div class="kludges">{_ATTACHED}</div></div>'),
            main(f'<div class="clear_fix">{link(f"{_VK}wall1001_1")}</div>'),
            small(f'<div class="clear_fix"><span>you {_AT}</span><div class="fl_r"></div></div>'),
        )
    ],
    # left out on purpose
    "profile/phone-changes.html": [item(main("SECRET"), small(_AT))],
    "profile/email-changes.html": [item(main("SECRET"), small(_AT))],
    "profile/blacklist.html": [item(main(link(f"{_VK}id9009", "SECRET")), small(_AT))],
    "payments/payments-history.html": [item(main("SECRET"))],
    "other/bans.html": [item(main("SECRET"), small(_AT))],
    "other/support.html": [item(main("SECRET"), small(_AT))],
    "other/external-contacts/archive_external_contacts_phone.html": [item(main("SECRET"))],
    "ads/interests.html": [item(main("SECRET"), small("x"))],
    "sessions/sessions0.html": [],
    "verification/verification.html": [],
    "index.html": [item(main(link("profile/page-info.html", "Profile")))],
}


def add_sections(path: Path, pages: dict[str, list[str]] | None = None) -> Path:
    """Puts the other pages of an archive next to the chats, in place of those with the same name."""
    pages = SECTIONS if pages is None else pages
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    for name, entries in pages.items():
        html = f"<!DOCTYPE html><html><body><h2>x</h2>{''.join(entries)}</body></html>"
        files[name] = html.encode("cp1251", "xmlcharrefreplace")
    files.setdefault("style.css", b"body {}")
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(zipfile.ZipInfo(name, ZIP_TIME), data)
    return path
