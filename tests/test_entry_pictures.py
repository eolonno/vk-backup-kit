"""Downloading the pictures of gifts, albums and the profile."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from tests import fake_export as fx
from tests.conftest import jpeg
from vkbackup.catalog import Catalog, _file
from vkbackup.config import ScopeConfig
from vkbackup.indexer import index_export
from vkbackup.models import Status
from vkbackup.report import estimate
from vkbackup.sections import Entry

PHOTO = "https://sun9-1.userapi.com/a.jpg?size=1&sign=x"  # in the album and in the profile
GIFTS = ["https://vk.ru/images/gift/7/256.png", "https://vk.ru/images/gift/8/256.png"]
STICKER = "https://vk.ru/sticker/1-23-256"  # an image without an extension
PICTURES = "SELECT section, status, sha256 FROM results JOIN entries ON id = -att_id ORDER BY id"


@pytest.fixture
def pictures(project, media):
    fx.add_sections(project.root / "Archive.zip")
    media.add(PHOTO, jpeg("green"))
    for url, color in zip(GIFTS, ("yellow", "red"), strict=True):  # red is also in a chat
        media.add(url, jpeg(color))
    assert project.run("index") == 0
    return media


@pytest.fixture
def pages(catalog, make_config, archive) -> Catalog:
    fx.add_sections(archive)
    index_export(make_config(), catalog)
    return catalog


def of_entries(catalog: Catalog, scope: ScopeConfig | None = None, **options) -> list[str | None]:
    queue = catalog.queue(scope or ScopeConfig(), **options)
    return [ref.url for ref in queue if ref.att_id < 0]


def test_pictures_are_stored_like_other_files(project, pictures, capsys):
    assert project.run("plan") == 0
    out = capsys.readouterr().out
    assert "to fetch: 8 items" in out and "pages of the archive" in out
    assert project.run("fetch") == 0
    assert sorted(pictures.calls).count(PHOTO) == 1 and set(GIFTS) < set(pictures.calls)
    found = project.sql(PICTURES)
    assert sorted(row[0] for row in found) == ["gifts", "gifts", "photos", "profile"]
    assert {row[1] for row in found} == {"verified"}
    shas = {row[2] for row in found}
    assert len(shas) == 3
    stored = {row[0] for row in project.sql("SELECT sha256 FROM stored")}
    assert shas < stored and len(stored) == 5
    calls = len(pictures.calls)
    for command in ("fetch", "metadata", "organize", "verify", "index", "fetch"):
        assert project.run(command) == 0
    assert len(pictures.calls) == calls and project.metrics["remaining"] == 0


def test_a_missing_picture_is_fetched_again(project, pictures):
    project.run("fetch")
    ((path,),) = project.sql(
        "SELECT path FROM stored s JOIN results r USING(sha256) JOIN entries ON id = -att_id"
        " WHERE section = 'photos'"
    )
    (project.store / path).unlink()
    assert project.run("verify", "--requeue") == 1
    assert project.run("fetch") == 0
    assert pictures.calls.count(PHOTO) == 2 and (project.store / path).is_file()


def test_a_failed_picture_is_tried_again_but_a_missing_one_is_not(project, pictures):
    pictures.routes[GIFTS[0]] = [(500, b"", {})]
    pictures.routes[GIFTS[1]] = [(404, b"", {})]
    for _ in range(2):  # server errors can pause a run
        project.run("fetch", "--kinds", "photo")
    statuses = [row[1] for row in project.sql(PICTURES) if row[0] == "gifts"]
    assert sorted(statuses) == ["not_found_or_denied", "retryable"]
    catalog = Catalog(project.root / "state" / "catalog.sqlite")
    try:
        assert of_entries(catalog) == [GIFTS[0]]
        assert sorted(of_entries(catalog, retry_failed=True)) == GIFTS
    finally:
        catalog.close()


def test_new_pictures_come_between_new_and_failed_files(pages):
    online = [ref.att_id for ref in pages.queue(ScopeConfig()) if ref.url_kind != "none"]
    files = [number for number in online if number > 0]
    assert online[len(files) :] == [number for number in online if number < 0]
    pages.record(files[0], Status.RETRYABLE, "r")
    assert [ref.att_id for ref in pages.queue(ScopeConfig())][-1] == files[0]


def test_every_failed_file_gets_its_turn(pages):
    numbers = [ref.att_id for ref in pages.queue(ScopeConfig()) if ref.url_kind != "none"]
    for number in numbers:
        pages.record(number, Status.RETRYABLE, "r")

    def first() -> int:
        return next(r.att_id for r in pages.queue(ScopeConfig()) if r.url_kind != "none")

    tried = []
    for _ in numbers:
        tried.append(first())
        pages.record(tried[-1], Status.RETRYABLE, "r")
    assert sorted(tried) == sorted(numbers)


OLD, NEW = "https://sun9-1.userapi.com/old.jpg?sign=1", "https://sun9-1.userapi.com/new.jpg?sign=1"


@pytest.mark.parametrize(
    ("entry", "picture", "kept"),
    [
        (Entry("profile", title="Photo"), NEW, False),
        (Entry("gifts", title="Alice", date_text="1 May 2020"), NEW, False),
        (Entry("profile", title="Photo"), OLD.replace("sign=1", "sign=2"), True),
        (Entry("profile", title="Photo"), OLD.replace("sun9-1", "sun9-2"), True),
        (Entry("profile", title="Photo"), "http://[broken", False),
        # The link says that it is the same photo, wherever VK keeps it now.
        (Entry("photos", group="1", url="https://vk.com/photo1_2"), NEW, True),
    ],
)
def test_a_replaced_picture_does_not_keep_the_old_file(catalog, entry, picture, kept):
    catalog.add_entries(entry.section, [replace(entry, picture=OLD)], complete=True)
    (number,) = [ref.att_id for ref in catalog.queue(ScopeConfig())]
    catalog.add_file("a" * 64, 1, "jpg", "image/jpeg", None)
    catalog.record(number, Status.VERIFIED, "r", sha256="a" * 64)
    assert catalog.verified_sha_for_url(OLD) == "a" * 64
    # An older archive changes nothing.
    older = [replace(entry, picture=NEW)]
    catalog.add_entries(entry.section, older, complete=True, refresh=False)
    assert catalog.verified_sha_for_url(OLD) == "a" * 64
    catalog.add_entries(entry.section, [replace(entry, picture=picture)], complete=True)
    assert catalog.verified_sha_for_url(picture) == ("a" * 64 if kept else None)
    assert of_entries(catalog) == ([] if kept else [picture])


@pytest.mark.parametrize("status", [Status.NOT_FOUND_OR_DENIED, Status.RETRYABLE])
@pytest.mark.parametrize("link", ["", "https://vk.com/photo1_2"])
@pytest.mark.parametrize(
    ("picture", "asked"),
    [
        (OLD, False),
        (OLD.replace("sign=1", "sign=2"), True),
        (OLD.replace("sun9-1", "sun9-2"), True),
        (NEW, True),
    ],
)
def test_a_failed_picture_gets_a_new_chance(catalog, status, link, picture, asked):
    entry = Entry("photos", group="1", url=link, date_text="1 May 2020", picture=OLD)
    catalog.add_entries("photos", [entry], complete=True)
    (number,) = [ref.att_id for ref in catalog.queue(ScopeConfig())]
    catalog.record(number, status, "r")
    attempts = "SELECT COUNT(*) FROM results"
    catalog.add_entries("photos", [replace(entry, picture=NEW)], complete=True, refresh=False)
    assert catalog.db.execute(attempts).fetchone()[0] == 1  # an older archive changes nothing
    catalog.add_entries("photos", [replace(entry, picture=picture)], complete=True)
    assert catalog.db.execute(attempts).fetchone()[0] == (0 if asked else 1)
    if asked:
        assert of_entries(catalog) == [picture]


@pytest.mark.parametrize(("before", "after"), [("", ""), (None, None), (None, "")])
def test_gifts_that_look_the_same_keep_their_pictures(catalog, before, after):
    def gift(name: str, sign: int) -> Entry:
        text = before if sign == 1 else after
        url = f"https://sun9-{sign}.userapi.com/{name}.jpg?sign={sign}"
        return Entry("gifts", title="Alice", date_text="1 May 2020", text=text, picture=url)

    catalog.add_entries("gifts", [gift("a", 1), gift("b", 1), gift("c", 1)], complete=True)
    for ref in catalog.queue(ScopeConfig()):
        sha = ref.url.split("/")[-1][0] * 64
        catalog.add_file(sha, 1, "jpg", "image/jpeg", None)
        catalog.record(ref.att_id, Status.VERIFIED, "r", sha256=sha)
    # One is gone, the others have changed places, and all addresses are new.
    catalog.add_entries("gifts", [gift("c", 2), gift("b", 2)], complete=True)
    assert of_entries(catalog) == []
    for name in "bc":
        assert catalog.verified_sha_for_url(gift(name, 2).picture) == name * 64


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("https://a.vk.com/1/x.jpg?s=1", "https://b.vk.com/1/x.jpg?s=2", True),
        ("https://a.vk.com/1/x.jpg", "https://a.vk.com/2/x.jpg", False),
        ("//a.vk.com/x.jpg", "//a.vk.com/y.jpg", False),
        ("https://a.vk.com", "https://b.vk.com", False),
        ("", "https://a.vk.com", False),
    ],
)
def test_when_two_addresses_are_the_same_file(one, other, same):
    assert (_file(one) == _file(other)) is same


def test_a_stored_picture_is_found_beside_a_failed_one(pages):
    same = [ref.att_id for ref in pages.queue(ScopeConfig()) if ref.url == PHOTO]
    assert len(same) == 2
    pages.add_file("a" * 64, 1, "jpg", "image/jpeg", None)
    for failed, stored in (same, same[::-1]):
        pages.record(stored, Status.VERIFIED, "r", sha256="a" * 64)
        pages.record(failed, Status.RETRYABLE, "r")
        assert pages.verified_sha_for_url(PHOTO) == "a" * 64


def test_an_estimate_reads_the_stored_pictures_once(pages, make_config):
    asked = []
    pages.db.set_trace_callback(asked.append)
    estimate(make_config(), pages, False, [], [])
    pages.db.set_trace_callback(None)
    assert sum("r.att_id < 0" in query for query in asked) == 1


@pytest.mark.parametrize(
    ("scope", "options", "count"),
    [
        ({}, {}, 4),
        ({}, {"kinds": ["photo"]}, 4),
        ({}, {"kinds": ["video"]}, 0),
        ({}, {"chats": [fx.ALICE]}, 0),
        ({"attachment_types": ("photo",)}, {}, 4),
        ({"attachment_types": ("doc",)}, {}, 0),
        ({"include_chats": ("alice*",)}, {}, 0),
        ({"exclude_chats": ("alice*",)}, {}, 4),
        ({"chat_kinds": ("dm",)}, {}, 0),
        ({"own_uploads_only": True}, {}, 0),
    ],
)
def test_the_choice_of_files(pages, scope, options, count):
    assert len(of_entries(pages, ScopeConfig(**scope), **options)) == count


def test_dates_limit_pictures_too(pages):
    assert len(of_entries(pages, ScopeConfig(date_from=date(2022, 4, 4)))) == 3  # not the profile
    assert len(of_entries(pages, ScopeConfig(date_to=date(2022, 4, 4)))) == 3
    assert of_entries(pages, ScopeConfig(date_from=date(2022, 4, 5))) == []


@pytest.mark.parametrize(
    ("url", "kind"),
    [
        (STICKER, "direct"),
        ("https://vk.com/photo1_2", "direct"),  # an image all the same
        ("https://example.org/a.png", "external"),
        ("p.png", "external"),
        ("http://[broken", "external"),
    ],
)
def test_only_images_of_vk_are_asked_for(pages, url, kind):
    pages.db.execute("UPDATE entries SET picture = ? WHERE section = 'photos'", (url,))
    assert [r.url_kind for r in pages.queue(ScopeConfig()) if r.url == url] == [kind]


def test_hidden_entries_have_no_picture(pages):
    pages.db.execute("UPDATE entries SET hidden = 1 WHERE section = 'profile'")
    assert len(of_entries(pages)) == 3


def test_an_estimate_counts_pictures(pages, make_config):
    cfg = make_config()
    assert estimate(cfg, pages, False, [], [])["files"] == 4 + 3
    assert estimate(cfg, pages, False, ["voice"], [])["files"] == 1
    pages.add_file("a" * 64, 1, "jpg", "image/jpeg", None)
    ref = next(r for r in pages.queue(ScopeConfig()) if r.url == PHOTO)
    pages.record(ref.att_id, Status.VERIFIED, "r", sha256="a" * 64)
    assert pages.verified_sha_for_url(PHOTO) == "a" * 64
    assert estimate(cfg, pages, False, [], [])["files"] == 4 + 2
