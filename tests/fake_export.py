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
