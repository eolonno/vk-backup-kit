"""Downloading the pictures of gifts, albums and the profile."""

from __future__ import annotations

from datetime import date

import pytest

from tests import fake_export as fx
from tests.conftest import jpeg
from vkbackup.catalog import Catalog
from vkbackup.config import ScopeConfig
from vkbackup.indexer import index_export
from vkbackup.models import Status
from vkbackup.report import estimate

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


def test_a_failed_picture_waits_behind_everything_else(project, pictures):
    pictures.routes[GIFTS[0]] = [(500, b"", {})]
    pictures.routes[GIFTS[1]] = [(404, b"", {})]
    assert project.run("fetch", "--kinds", "photo") == 2  # four server errors pause the run
    assert project.run("fetch", "--kinds", "photo") == 2  # everything else comes first now
    statuses = [row[1] for row in project.sql(PICTURES) if row[0] == "gifts"]
    assert sorted(statuses) == ["not_found_or_denied", "retryable"]
    catalog = Catalog(project.root / "state" / "catalog.sqlite")
    try:
        assert of_entries(catalog) == [GIFTS[0]]
        assert catalog.queue(ScopeConfig())[-1].url == GIFTS[0]
        assert sorted(of_entries(catalog, retry_failed=True)) == GIFTS
    finally:
        catalog.close()


def test_the_least_tried_picture_comes_first(pages):
    first, second, *_ = [ref.att_id for ref in pages.queue(ScopeConfig()) if ref.att_id < 0]
    for number in (first, first, second):
        pages.record(number, Status.RETRYABLE, "r")
    failed = [ref.att_id for ref in pages.queue(ScopeConfig())][-2:]
    assert failed == [second, first]


def test_new_pictures_come_before_known_bad_files(pages):
    assert pages.queue(ScopeConfig())[0].att_id < 0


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
