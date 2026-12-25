"""The pages of an archive next to the chats. All people and texts are invented."""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import timedelta, timezone
from typing import Any

import pytest

from tests import fake_export as fx
from vkbackup.export import VkExport, open_export
from vkbackup.sections import Entry, Sections, place

TZ = timezone(timedelta(hours=3))
AT = "2022-04-04T07:05:00+03:00"
WRITTEN = "4 Apr 2022 at 7:05 am"
DATE: dict[str, Any] = {"ts_iso": AT, "date_text": WRITTEN}
VK = "https://vk.ru/"
PHOTO = "https://sun9-1.userapi.com/a.jpg?size=1&sign=x"


@pytest.fixture
def sections(tmp_path) -> Iterator[Sections]:
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with open_export(fx.add_sections(path)) as source:
        yield Sections(VkExport(source, TZ))


@pytest.mark.parametrize(
    ("name", "entries"),
    [
        ("profile/name-changes.html", [Entry("names", text="Olga Old to Olga Owner", **DATE)]),
        ("profile/friends0.html",
         [Entry("friends", person_id=2002, title="Alice Example", url=f"{VK}id2002", **DATE)]),
        ("profile/friends-requests0.html",
         [Entry("requests", person_id=3003, title="Bob Example", url=f"{VK}id3003")]),
        ("profile/friends-idols0.html",
         [Entry("idols", person_id=4004, title="Star Example", url=f"{VK}id4004")]),
        ("profile/subscriptions0.html",
         [Entry("subscriptions", person_id=-55, title="Cats", url=f"{VK}public55"),
          Entry("subscriptions", person_id=-56, title="Dogs", url=f"{VK}club56", extra="Closed"),
          Entry("subscriptions", title="Named page", url=f"{VK}some_name")]),
        ("profile/gifts.html",
         [Entry("gifts", person_id=2002, title="Alice Example", text="Happy day!\n- Alice",
                picture=f"{VK}images/gift/7/256.png", **DATE),
          Entry("gifts", person_id=-56, title="Dogs",
                picture=f"{VK}images/gift/8/256.png", **DATE)]),
        ("profile/stories.html", [Entry("stories", url=f"{VK}story1001_1", **DATE)]),
        ("profile/documents.html",
         [Entry("documents", title="plan.pdf", url=f"{VK}doc1001_2", **DATE)]),
        ("comments/comments.html",
         [Entry("comments", text="Nice", url=f"{VK}wall-55_1?reply=2", **DATE),
          Entry("comments", url=f"{VK}wall-55_1?reply=3", **DATE,
                attachments=(("Photo", f"{VK}photo5_6"),))]),
        ("comments/comments100.html",
         [Entry("comments", text="Old one", url=f"{VK}wall2002_1?reply=4", **DATE)]),
        ("likes/photo/likes0.html", [Entry("likes", group="photo", url=f"{VK}photo-55_9")]),
        ("likes/wall/likes0.html", [Entry("likes", group="wall", url=f"{VK}wall-55_9")]),
        ("photos/photo-albums/-6.html",
         [Entry("photos", group="-6", album="Profile photos", text="At the sea", url=f"{VK}photo1001_5",
                picture=PHOTO, **DATE)]),
        ("photos/photo-comments/5/comments0.html",
         [Entry("photo_comments", group="5", person_id=2002, title="Alice Example", text="Wow!",
                **DATE)]),
        ("video/video-albums/-2.html",
         [Entry("videos", group="-2", album="Uploaded", title="My film", url=f"{VK}video1001_3",
                extra="1:05 | 9 views", **DATE)]),
        ("audio/audio-albums/7/audios0.html",
         [Entry("music", group="7", album="Mine", title="Band — Song", extra="3:21")]),
        ("bookmarks/post/bookmarks0.html", [Entry("bookmarks", group="post", url=f"{VK}wall-55_8")]),
        ("bookmarks/video/bookmarks0.html",
         [Entry("bookmarks", group="video", title="A film", url=f"{VK}video-55_7")]),
        ("bookmarks/product/bookmarks0.html", []),
        ("apps/installed-apps.html",
         [Entry("apps", title="Chess", url=f"{VK}app77",
                extra="Install date: unknown\nAccess to friends")]),
        ("wall/wall0.html",
         [Entry("wall", text="Hello\nwall", url=f"{VK}wall1001_1", **DATE,
                attachments=(("Photo", f"{VK}photo5_6"),))]),
    ],
)  # fmt: skip
def test_reads_a_section(sections, name, entries):
    assert sections.entries(name) == entries


def test_the_profile_has_no_contact_data(sections):
    assert sections.entries("profile/page-info.html") == [
        Entry("profile", title="Photo", picture=PHOTO),
        Entry("profile", title="Full name", text="Olga Owner"),
        Entry("profile", title="School", text="Minsk, School № 9"),
        *(
            Entry("profile", title=label, hidden=True)
            for label in ("Mobile", "Alt. phone", "Phone number", "Email", "Linked device")
        ),
    ]


@pytest.mark.parametrize(
    ("label", "kept"),
    [("Телефон", True), ("Skype", True), ("Электронная почта", True), ("Моб. тел.", False),
     ("Telegram", False), ("Kontakt", False), ("", False)],
)  # fmt: skip
def test_only_the_label_of_a_contact_field_is_kept(tmp_path, label, kept):
    entry = fx.item(fx.small(label), "<div>SECRET</div>", '<img src="SECRET">')
    assert read(tmp_path, "profile/page-info.html", entry) == [
        Entry("profile", title=label if kept else "", hidden=True)
    ]


@pytest.mark.parametrize("parts", [("<div>+375 SECRET</div>",), (fx.small("+375 00 1"),)])
def test_a_number_in_place_of_a_label_is_not_kept(tmp_path, parts):
    assert read(tmp_path, "profile/page-info.html", fx.item(*parts)) == [
        Entry("profile", hidden=True)
    ]


def test_every_file_of_an_archive_has_a_place(sections):
    states = {name: place(name).state for name in sections.export.source.names()}
    assert "unknown" not in states.values()
    secret = {n for n, entries in fx.SECTIONS.items() if "SECRET" in "".join(entries)}
    assert {n for n in secret if states[n] != "skipped"} == {"profile/page-info.html"}


@pytest.mark.parametrize(
    "name",
    [
        "profile/blacklist.htmlx",
        "payments/new.html",
        "ads/new.html",
        "sessions/x.html",
        "index.html\n",
        "index.htmlx",
        "profile/gifts.htmlx",
        "messages/1/messages0.htmlx",
        "../index.html",
        "profile/new-thing.html",
        "clips/clips0.html",
        "likes/photo/other.html",
        "x.html",
        "",
    ],
)
def test_a_file_that_nobody_knows_is_not_hidden(name):
    assert place(name).state == "unknown"


def test_nothing_that_is_left_out_can_be_read(sections):
    for name in sections.export.source.names():
        if place(name).state != "section":
            with pytest.raises(ValueError, match="not a section"):
                sections.entries(name)
        else:
            assert "SECRET" not in repr(sections.entries(name))


def test_an_album_without_a_title_keeps_its_number(tmp_path):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    name = "photos/photo-albums/-6.html"
    with open_export(fx.add_sections(path, {name: fx.SECTIONS[name]})) as source:
        (entry,) = Sections(VkExport(source, TZ)).entries(name)
    assert (entry.group, entry.album) == ("-6", "")


def test_a_person_with_an_impossible_number_keeps_the_name(tmp_path):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    url = f"{VK}id{'9' * 30}"
    page = {"profile/friends0.html": [fx.item(fx.main(fx.link(url, "Alice")), fx.small("soon"))]}
    with open_export(fx.add_sections(path, page)) as source:
        found = Sections(VkExport(source, TZ)).entries("profile/friends0.html")
    assert found == [Entry("friends", title="Alice", url=url, date_text="soon")]


def read(tmp_path, name: str, *entries: str) -> list[Entry]:
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with open_export(fx.add_sections(path, {name: list(entries)})) as source:
        return Sections(VkExport(source, TZ)).entries(name)


def test_a_name_that_looks_like_a_date_is_not_the_date(tmp_path):
    name = "1 Jan 2001 at 1:00 am"
    sender = fx.link(f"{VK}id2002", name) + " 4 Apr 2022 at 7:05 am"
    (gift,) = read(tmp_path, "profile/gifts.html", fx.item(fx.main(), fx.main(), fx.small(sender)))
    assert (gift.title, gift.ts_iso) == (name, AT)


def test_a_gift_without_a_sender_keeps_its_date(tmp_path):
    entry = fx.item(fx.main(), fx.main("Hi"), fx.small("4 Apr 2022 at 7:05 am"))
    assert read(tmp_path, "profile/gifts.html", entry) == [Entry("gifts", text="Hi", **DATE)]


def test_a_comment_without_a_text_part(tmp_path):
    entry = fx.item(fx.main(fx.link(f"{VK}wall-55_1", "address")))
    found = read(tmp_path, "comments/comments.html", entry)
    assert found == [Entry("comments", url=f"{VK}wall-55_1")]


@pytest.mark.parametrize("name", [n for n in fx.SECTIONS if place(n).state == "section"])
@pytest.mark.parametrize("parts", [(), (fx.main(),), (fx.small(),), (fx.main("a"), fx.small("b"))])
def test_an_incomplete_entry_does_not_end_the_import(tmp_path, name, parts):
    (entry,) = read(tmp_path, name, fx.item(*parts))
    assert entry.section == place(name).section and entry.ts_iso is None


def test_an_album_with_an_empty_title_keeps_its_number(tmp_path):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    name, albums = "photos/photo-albums/-6.html", "photos/photo-albums.html"
    pages = {
        name: fx.SECTIONS[name],
        albums: [fx.item(fx.main(fx.link("photo-albums/-6.html", " "))), fx.item(fx.main("x"))],
    }
    with open_export(fx.add_sections(path, pages)) as source:
        assert Sections(VkExport(source, TZ)).entries(name)[0].album == ""


def test_people_without_a_link_keep_their_name(tmp_path):
    date = "4 Apr 2022 at 7:05 am"
    for name, entry, wanted in [
        ("profile/friends0.html", fx.item(fx.main("DELETED"), fx.small(date)),
         Entry("friends", title="DELETED", **DATE)),
        ("profile/subscriptions0.html", fx.item(fx.main("Gone")),
         Entry("subscriptions", title="Gone")),
        ("profile/gifts.html", fx.item(fx.main(), fx.main("Hi"), fx.small(f"Unknown sender {date}")),
         Entry("gifts", title="Unknown sender", text="Hi", **DATE)),
        ("photos/photo-comments/5/comments0.html",
         fx.item(fx.main(f'<div class="reply-header">DELETED {date}</div>'), fx.main("Wow")),
         Entry("photo_comments", group="5", title="DELETED", text="Wow", **DATE)),
    ]:  # fmt: skip
        assert read(tmp_path, name, entry) == [wanted]


def test_a_comment_without_an_address_keeps_its_text(tmp_path):
    assert read(tmp_path, "comments/comments.html", fx.item(fx.main("Only text"))) == [
        Entry("comments", text="Only text")
    ]


def test_the_link_of_an_attachment_is_not_the_address(tmp_path):
    attached = (
        '<div class="attachment"><div class="attachment__description">Photo</div>'
        f"{fx.link(f'{VK}photo5_6')}</div>"
    )
    assert read(tmp_path, "wall/wall0.html", fx.item(fx.main(f"Hello{attached}"))) == [
        Entry("wall", text="Hello", attachments=(("Photo", f"{VK}photo5_6"),))
    ]


def test_a_date_that_cannot_be_read_is_kept_as_it_is(tmp_path):
    entry = fx.item(fx.main(fx.link(f"{VK}story1_1")), fx.small("le 4 avril 2022"))
    assert read(tmp_path, "profile/stories.html", entry) == [
        Entry("stories", url=f"{VK}story1_1", date_text="le 4 avril 2022")
    ]


def test_an_emoji_is_not_the_picture_of_a_gift(tmp_path):
    text = 'Hi <img class="emoji" src="/emoji/1.png" alt="😀">'
    (gift,) = read(tmp_path, "profile/gifts.html", fx.item(fx.main(), fx.main(text)))
    assert (gift.text, gift.picture) == ("Hi 😀", "")


@pytest.mark.parametrize("label", ["olga.owner", "Skype: olga_owner", "olga (at) example.org"])
def test_a_label_that_can_be_a_value_is_not_kept(tmp_path, label):
    entry = fx.item(fx.small(label), "<div>SECRET</div>")
    assert read(tmp_path, "profile/page-info.html", entry) == [Entry("profile", hidden=True)]


def test_a_field_with_a_second_label_is_hidden(tmp_path):
    entry = fx.item(fx.small("City"), fx.small("Mobile"), "<div>SECRET</div>")
    assert read(tmp_path, "profile/page-info.html", entry) == [
        Entry("profile", title="Mobile", hidden=True)
    ]


def test_all_values_of_a_field_are_kept(tmp_path):
    entry = fx.item(fx.small("Languages"), "<div>English</div>", "<div>Polish</div>")
    assert read(tmp_path, "profile/page-info.html", entry) == [
        Entry("profile", title="Languages", text="English\nPolish")
    ]


def test_a_link_title_that_is_part_of_the_address_is_kept(tmp_path):
    entry = fx.item(fx.main(fx.link(f"{VK}news/5", "news")), fx.small())
    (found,) = read(tmp_path, "bookmarks/post/bookmarks0.html", entry)
    assert (found.title, found.url) == ("news", f"{VK}news/5")


@pytest.mark.parametrize(
    ("text", "title", "moment", "written"),
    [
        (f"1 Jan 2001 at 1:00 am {WRITTEN}", "1 Jan 2001 at 1:00 am", AT, WRITTEN),
        (f"{WRITTEN} Bob {WRITTEN}", f"{WRITTEN} Bob", AT, WRITTEN),
        ("Bob 31 Feb 2022 at 7:05 am", "Bob", None, "31 Feb 2022 at 7:05 am"),
        ("Bob le 4 avril", "Bob le 4 avril", None, ""),
    ],
)
def test_the_date_behind_a_deleted_person(tmp_path, text, title, moment, written):
    entry = fx.item(fx.main(), fx.main("Hi"), fx.small(text))
    assert read(tmp_path, "profile/gifts.html", entry) == [
        Entry("gifts", title=title, text="Hi", ts_iso=moment, date_text=written)
    ]


def test_a_date_in_its_own_element(tmp_path):
    sender = f"{fx.link(f'{VK}id2002', 'Alice')} <span>{WRITTEN}</span>"
    (gift,) = read(tmp_path, "profile/gifts.html", fx.item(fx.main(), fx.main(), fx.small(sender)))
    assert (gift.title, gift.ts_iso, gift.date_text) == ("Alice", AT, WRITTEN)


@pytest.mark.parametrize(
    "behind",
    [f" <!-- x --> {WRITTEN}", f" <?x y?> {WRITTEN}", f"<b>and</b> {WRITTEN}"],
)
def test_what_is_between_a_name_and_its_date(tmp_path, behind):
    sender = fx.link(f"{VK}id2002", "Alice") + behind
    (gift,) = read(tmp_path, "profile/gifts.html", fx.item(fx.main(), fx.main(), fx.small(sender)))
    assert (gift.title, gift.ts_iso, gift.date_text) == ("Alice", AT, WRITTEN)


def test_a_name_inside_another_element(tmp_path):
    sender = f"<div><b>{fx.link(f'{VK}id2002', 'Alice')}</b></div> {WRITTEN}"
    (gift,) = read(tmp_path, "profile/gifts.html", fx.item(fx.main(), fx.main(), fx.small(sender)))
    assert (gift.title, gift.ts_iso, gift.date_text) == ("Alice", AT, WRITTEN)


def test_a_text_full_of_dates_is_read_quickly(tmp_path):
    entry = fx.item(fx.main(), fx.main(), fx.small(f"{WRITTEN} " * 8000))
    started = time.monotonic()
    (gift,) = read(tmp_path, "profile/gifts.html", entry)
    assert time.monotonic() - started < 5 and gift.ts_iso == AT


@pytest.mark.parametrize(
    "parts",
    [
        (fx.small("City"), "<div><div>Mobile</div>SECRET</div>"),
        (fx.small("City"), '<div class="item__tertiary ">Mobile:</div>', "<div>SECRET</div>"),
        (fx.small("City"), "<div><b>Телефон</b> SECRET</div>"),
    ],
)
def test_a_contact_label_anywhere_hides_the_field(tmp_path, parts):
    (field,) = read(tmp_path, "profile/page-info.html", fx.item(*parts))
    assert field.hidden and "SECRET" not in repr(field)
