"""Saving the pages next to the chats: friends, gifts, comments, likes and so on."""

from __future__ import annotations

import errno
import json
import os
import sqlite3
import time
import zipfile
from pathlib import Path

import pytest

from tests import fake_export as fx
from tests.test_worker import Box
from vkbackup import indexer
from vkbackup.catalog import Catalog
from vkbackup.indexer import index_export
from vkbackup.sections import Entry, entry_key

VK = "https://vk.ru/"
DATE = "4 Apr 2022 at 7:05 am"
LATER = "4 Apr 2022 at 7:05 pm"
FRIENDS = "profile/friends0.html"
GIFTS = "profile/gifts.html"
LIKES = "likes/photo/likes0.html"


def friend(number: int, name: str) -> str:
    return fx.item(fx.main(fx.link(f"{VK}id{number}", name)), fx.small(DATE))


def gift(text: str, name: str = "Alice") -> str:
    sender = f"{fx.link(f'{VK}id2002', name)} {DATE}"
    return fx.item(fx.main('<img src="p.png">'), fx.main(text), fx.small(sender))


def like(number: int) -> str:
    return fx.item(fx.main(fx.link(f"{VK}photo1_{number}")))


@pytest.fixture
def save(catalog, make_config, tmp_path):
    """Imports an archive with these pages; ``age`` is in seconds."""

    def run(pages: dict[str, list[str]] | None = None, *, age: float = 0, **tables) -> None:
        path = fx.build(
            tmp_path / "Archive.zip",
            {fx.ALICE: ("Alice", [fx.Msg(1, "7:00:00 am on 4 Apr 2022", text="Hello")])},
        )
        fx.add_sections(path, pages)
        moment = time.time() - age
        os.utime(path, (moment, moment))
        index_export(make_config(**tables), catalog)

    return run


def rows(catalog: Catalog, section: str, columns: str = "title, current") -> list[tuple]:
    query = f"SELECT {columns} FROM entries WHERE section = ? ORDER BY position, id"
    return [tuple(row) for row in catalog.db.execute(query, (section,))]


def coverage(catalog: Catalog) -> dict[str, tuple[str, int]]:
    return {r[0]: (r[1], r[2]) for r in catalog.db.execute("SELECT * FROM coverage")}


def test_everything_is_saved(catalog, save):
    save()
    counts = dict(catalog.db.execute("SELECT section, COUNT(*) FROM entries GROUP BY section"))
    assert len(counts) >= 17 and counts["gifts"] == 2
    columns = "person_id, title, text, picture, ts_iso, ts, date_text, current, hidden"
    assert rows(catalog, "friends", columns)[0] == (
        2002, "Alice Example", "", "", "2022-04-04T07:05:00+03:00", 1649045100, DATE, 1, 0,
    )  # fmt: skip
    (wall,) = rows(catalog, "wall", "attachments")
    assert json.loads(wall[0]) == [["Photo", f"{VK}photo5_6"]]
    assert (1, "") in rows(catalog, "profile", "hidden, text")
    dump = "\n".join(catalog.db.iterdump())
    assert "SECRET" not in dump


def test_importing_again_changes_nothing(catalog, save):
    save()
    before = catalog.db.execute("SELECT * FROM entries ORDER BY id").fetchall()
    save()
    assert catalog.db.execute("SELECT * FROM entries ORDER BY id").fetchall() == before


def test_a_newer_archive_updates_and_keeps_what_is_gone(catalog, save):
    save({FRIENDS: [friend(1, "Ann"), friend(2, "Bob")]}, age=100)
    save({FRIENDS: [friend(3, "Cid"), friend(2, "Robert")]})
    assert sorted(rows(catalog, "friends")) == [("Ann", 0), ("Cid", 1), ("Robert", 1)]


def test_an_older_archive_only_adds(catalog, save):
    save({FRIENDS: [friend(2, "Robert")]})
    before = coverage(catalog)
    save({FRIENDS: [friend(1, "Ann"), friend(2, "Bob")], GIFTS: [gift("Hi")]}, age=100)
    assert sorted(rows(catalog, "friends")) == [("Ann", 0), ("Robert", 1)]
    # Of gifts, it is the newest archive that has any.
    assert rows(catalog, "gifts") == [("Alice", 1)]
    assert coverage(catalog) == before
    save({FRIENDS: [friend(1, "Anna")]}, age=50)  # newer than the last, not than the newest
    assert ("Ann", 0) in rows(catalog, "friends")


def test_an_archive_from_the_future_does_not_block_later_ones(catalog, save):
    save({FRIENDS: [friend(1, "Ann")]}, age=-86400)
    save({FRIENDS: [friend(1, "Anna")]})
    assert rows(catalog, "friends") == [("Anna", 1)]


def test_a_section_that_was_not_exported_stays(catalog, save):
    """The user chooses what VK puts into an archive."""
    save({FRIENDS: [friend(1, "Ann")]}, age=100)
    save({GIFTS: [gift("Hi")]})
    assert rows(catalog, "friends") == [("Ann", 1)]


def test_a_damaged_page_costs_nothing_else(catalog, save, monkeypatch):
    save({FRIENDS: [friend(1, "Ann")], "profile/friends1.html": [friend(2, "Bob")]}, age=100)
    original = indexer.Sections.entries

    def entries(self, name):
        if name == FRIENDS:
            raise indexer.BadExportError("the export is damaged")
        return original(self, name)

    monkeypatch.setattr(indexer.Sections, "entries", entries)
    save({FRIENDS: [], "profile/friends1.html": [friend(2, "Robert")], GIFTS: [gift("Hi")]})
    assert sorted(rows(catalog, "friends")) == [("Ann", 1), ("Robert", 1)]
    assert rows(catalog, "gifts") == [("Alice", 1)]
    assert coverage(catalog)[FRIENDS] == ("damaged", 0)
    assert catalog.totals()["messages"] == 1 and catalog.get_meta("import_running") is None


def test_a_damaged_page_still_counts_as_the_newest(catalog, save, monkeypatch):
    original = indexer.Sections.entries

    def entries(self, name):
        if name == FRIENDS:
            raise indexer.BadExportError("the export is damaged")
        return original(self, name)

    with monkeypatch.context() as patch:
        patch.setattr(indexer.Sections, "entries", entries)
        save({FRIENDS: [], "profile/friends1.html": [friend(2, "Robert")]})
    save({FRIENDS: [friend(2, "Bob")]}, age=100)
    assert rows(catalog, "friends") == [("Robert", 1)]


def test_a_damaged_album_list_costs_only_new_titles(catalog, save, monkeypatch):
    albums = "photos/photo-albums.html"
    photo = fx.item(fx.main(fx.link(f"{VK}photo1_5")), fx.main("At the sea"))
    pages = {
        albums: [fx.item(fx.main(fx.link("photo-albums/7.html", "Summer")))],
        "photos/photo-albums/7.html": [photo],
        "photos/photo-albums/8.html": [photo],
    }
    save(pages, age=100)
    before = rows(catalog, "photos", "group_id, album, current")
    assert before == [("7", "Summer", 1), ("8", "", 1)]
    original = indexer.VkExport.items

    def items(self, name):
        if name == albums:
            raise indexer.BadExportError("the export is damaged")
        return original(self, name)

    monkeypatch.setattr(indexer.VkExport, "items", items)
    save(pages)
    assert rows(catalog, "photos", "group_id, album, current") == before
    files = coverage(catalog)
    assert files[albums] == ("damaged", 0)
    assert files["photos/photo-albums/7.html"] == files["photos/photo-albums/8.html"] == ("read", 1)


def test_an_older_archive_fills_in_missing_album_titles(catalog):
    def photo(number: int, album: str) -> Entry:
        return Entry("photos", "7", album, url=f"{VK}photo1_{number}")

    add(catalog, photo(1, ""), photo(2, "Winter"))
    add(catalog, photo(1, "Summer"), photo(2, "Old"), refresh=False)
    assert rows(catalog, "photos", "album, current") == [("Summer", 1), ("Winter", 1)]


@pytest.mark.parametrize("name", ["index.html", "photos/photo-albums.html"])
def test_an_index_page_without_permission_costs_only_itself(catalog, save, monkeypatch, name):
    original = indexer.VkExport.items

    def items(self, page):
        if page == name:
            raise PermissionError(13, "Permission denied")
        return original(self, page)

    monkeypatch.setattr(indexer.VkExport, "items", items)
    photo = fx.item(fx.main(fx.link(f"{VK}photo1_5")), fx.main("At the sea"))
    save({name: [], "photos/photo-albums/7.html": [photo]})
    assert len(rows(catalog, "photos")) == 1
    assert coverage(catalog)[name] == ("damaged", 0)


@pytest.mark.parametrize("name", ["index.html", "photos/photo-albums.html"])
def test_a_failing_disk_at_an_index_page_stops_the_import(catalog, save, monkeypatch, name):
    original = indexer.VkExport.items

    def items(self, page):
        if page == name:
            raise OSError(errno.EIO, "Input/output error")
        return original(self, page)

    monkeypatch.setattr(indexer.VkExport, "items", items)
    photo = fx.item(fx.main(fx.link(f"{VK}photo1_5")), fx.main("At the sea"))
    with pytest.raises(OSError, match="Input/output"):
        save({name: [], "photos/photo-albums/7.html": [photo]})
    assert rows(catalog, "photos") == []


def test_a_failing_disk_at_a_list_of_albums_is_not_hidden():
    class Export:
        def items(self, page):
            raise OSError(errno.EIO, "Input/output error")

    with pytest.raises(OSError, match="Input/output"):
        indexer.Sections(Export())._album_titles("photos")


def test_a_section_page_without_permission_stops_the_import(catalog, save, monkeypatch):
    original = indexer.Sections.entries

    def entries(self, page):
        if page == FRIENDS:
            raise PermissionError(13, "Permission denied")
        return original(self, page)

    monkeypatch.setattr(indexer.Sections, "entries", entries)
    with pytest.raises(PermissionError):
        save({FRIENDS: [friend(1, "Ann")]})


def test_an_import_that_stops_leaves_no_half_section(catalog, save, monkeypatch):
    save({FRIENDS: [friend(1, "Ann"), friend(2, "Bob")]}, age=100)
    original = indexer.Sections.entries

    def entries(self, name):
        if name == GIFTS:
            raise KeyboardInterrupt
        return original(self, name)

    monkeypatch.setattr(indexer.Sections, "entries", entries)
    with pytest.raises(KeyboardInterrupt):
        save({FRIENDS: [friend(3, "Cid")], GIFTS: [gift("Hi")]})
    catalog.db.rollback()
    assert rows(catalog, "friends") == [("Ann", 1), ("Bob", 1)]
    assert catalog.get_meta("import_running") == "1"


def test_a_stop_while_saving_leaves_no_half_section(catalog, save, monkeypatch):
    save({FRIENDS: [friend(1, "Ann")], GIFTS: [gift("Hi")]}, age=100)
    original = Catalog.add_entries

    def add(self, section, *args, **kwargs):
        original(self, section, *args, **kwargs)
        raise KeyboardInterrupt

    monkeypatch.setattr(Catalog, "add_entries", add)
    with pytest.raises(KeyboardInterrupt):
        save({FRIENDS: [friend(3, "Cid")], GIFTS: [gift("Hi")]})
    catalog.commit()  # as whatever comes next would do
    assert rows(catalog, "friends") == [("Ann", 1)]


def said(text: str, picture: str = "p.png") -> str:
    """A gift of the same person in the same minute."""
    sender = f"{fx.link(f'{VK}id2002', 'Alice')} {DATE}"
    return fx.item(fx.main(f'<img src="{picture}">'), fx.main(text), fx.small(sender))


@pytest.mark.parametrize("ages", [(100, 0), (0, 100)])
def test_a_text_never_replaces_another(catalog, save, ages):
    """Entries of one person in the same minute differ only by their text."""
    archives = {100: [said("Wow"), said("Nice")], 0: [said("Nice")]}
    for age in ages:
        save({GIFTS: archives[age]}, age=age)
    assert sorted(rows(catalog, "gifts", "text, current")) == [("Nice", 1), ("Wow", 0)]
    save({GIFTS: archives[0]})
    assert sorted(rows(catalog, "gifts", "text, current")) == [("Nice", 1), ("Wow", 0)]


def test_gifts_without_a_text_are_told_apart_by_their_picture(catalog, save):
    save({GIFTS: [said("", "a.png"), said("", "b.png")]}, age=100)
    save({GIFTS: [said("", "b.png")]})
    assert sorted(rows(catalog, "gifts", "picture, current")) == [("a.png", 0), ("b.png", 1)]
    save({GIFTS: [said("", "a.png"), said("", "c.png")]})  # VK moved one of the pictures
    assert len(rows(catalog, "gifts")) == 2


def add(catalog: Catalog, *entries: Entry, **options) -> None:
    catalog.add_entries(entries[0].section, entries, **{"complete": True, **options})


def test_profile_fields_that_occur_twice(catalog):
    def school(name: str) -> Entry:
        return Entry("profile", title="School", text=name)

    add(catalog, school("One"), school("Two"))
    add(catalog, school("Two"))
    assert sorted(rows(catalog, "profile", "text, current")) == [("One", 0), ("Two", 1)]


def test_what_occurs_once_is_replaced(catalog):
    for name in ("Old", "New"):
        add(catalog, Entry("profile", title="City", text=name))
        add(catalog, Entry("photos", url=f"{VK}photo1_1", text=name))
        add(catalog, Entry("documents", url=f"{VK}doc1_1", title=name, text=name))
    for section in ("profile", "photos", "documents"):
        assert rows(catalog, section, "text, current") == [("New", 1)]
    add(catalog, Entry("profile", title="City", text="Older"), refresh=False)
    assert rows(catalog, "profile", "text, current") == [("New", 1)]


def test_one_more_equal_entry_is_added(catalog, save):
    save({GIFTS: [said("Hi")]}, age=100)
    save({GIFTS: [said("Hi"), said("Hi")]})
    assert rows(catalog, "gifts", "text, current") == [("Hi", 1), ("Hi", 1)]


def test_a_moved_picture_belongs_to_the_current_entry(catalog, save):
    save({GIFTS: [said("Hi", "a.png"), said("Hi", "b.png")]}, age=100)
    save({GIFTS: [said("Hi", "b.png")]}, age=50)
    save({GIFTS: [said("Hi", "c.png")]})
    assert sorted(rows(catalog, "gifts", "picture, current")) == [("a.png", 0), ("c.png", 1)]


def test_switching_texts_off_and_on_adds_nothing(catalog, save):
    save({GIFTS: [said("", "a.png"), said("Hi", "b.png")]}, age=100)
    save({GIFTS: [said("", "a.png"), said("Hi", "b.png")]}, export={"index_text": False})
    assert rows(catalog, "gifts", "text, current") == [(None, 1), (None, 1)]
    save({GIFTS: [said("", "c.png"), said("Hi", "d.png")]})  # the pictures moved as well
    assert rows(catalog, "gifts", "text, current") == [("", 1), ("Hi", 1)]


def test_a_text_that_only_an_older_archive_has_comes_back(catalog, save):
    old, new = {GIFTS: [said("Wow"), said("Nice")]}, {GIFTS: [said("Nice")]}
    save(old, age=100)
    save(new)
    save(new, export={"index_text": False})
    assert rows(catalog, "gifts", "text") == [(None,), (None,)]
    save(new)
    save(old, age=100)
    assert sorted(rows(catalog, "gifts", "text, current")) == [("Nice", 1), ("Wow", 0)]


def test_an_older_archive_without_texts_removes_none(catalog):
    add(catalog, Entry("gifts", title="A", text="Hi"))
    add(catalog, Entry("gifts", title="A", text=None), refresh=False)
    assert ("Hi", 1) in rows(catalog, "gifts", "text, current")


def test_entries_without_texts_are_told_apart_by_their_picture(catalog):
    def one(picture: str, text: str | None) -> Entry:
        return Entry("gifts", title="A", picture=picture, text=text)

    add(catalog, one("a.png", None), one("b.png", None))
    add(catalog, one("b.png", "B"), one("a.png", "A"))
    found = rows(catalog, "gifts", "id, picture, text")
    assert sorted(found) == [(1, "a.png", "A"), (2, "b.png", "B")]


def test_only_one_for_one_is_replaced(catalog):
    def school(name: str) -> Entry:
        return Entry("profile", title="School", text=name)

    add(catalog, school("One"))
    add(catalog, school("Two"), school("Three"))
    found = sorted(rows(catalog, "profile", "text, current"))
    assert found == [("One", 0), ("Three", 1), ("Two", 1)]
    add(catalog, school("Four"))
    assert len(rows(catalog, "profile")) == 4


def test_photos_without_a_link_are_not_replaced(catalog):
    for text in ("One", "Two"):
        add(catalog, Entry("photos", group="1", date_text=DATE, text=text))
    assert sorted(rows(catalog, "photos", "text, current")) == [("One", 0), ("Two", 1)]


def test_comments_under_one_link_are_all_kept(catalog):
    def comment(text: str) -> Entry:
        return Entry("comments", url=f"{VK}wall1_1", text=text)

    add(catalog, comment(""))
    add(catalog, comment("Hi"))
    add(catalog, comment("Before"), refresh=False)
    found = sorted(rows(catalog, "comments", "text, current"))
    assert found == [("", 0), ("Before", 0), ("Hi", 1)]


@pytest.mark.parametrize("name", [FRIENDS, "profile/new-thing.html", "style.css"])
def test_a_file_that_is_twice_in_the_archive(catalog, save, name, monkeypatch):
    original = indexer.VkExport.__init__

    def init(self, source, *args, **kwargs):
        names = source.names()
        source.names = lambda: [*names, name]
        original(self, source, *args, **kwargs)

    monkeypatch.setattr(indexer.VkExport, "__init__", init)
    save({FRIENDS: [friend(1, "Ann")], "profile/new-thing.html": [fx.item("x")]})
    assert rows(catalog, "friends") == [("Ann", 1)] and coverage(catalog)[FRIENDS] == ("read", 1)
    assert catalog.get_meta("import_running") is None


def test_a_file_name_that_is_not_utf8(catalog, make_config, tmp_path):
    archive = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [fx.Msg(1, "x")])})
    with zipfile.ZipFile(archive) as packed:
        packed.extractall(tmp_path / "folder")
    (tmp_path / "folder" / os.fsdecode(b"caf\xe9.txt")).write_bytes(b"x")
    index_export(make_config(export={"path": str(tmp_path / "folder")}), catalog)
    assert coverage(catalog)["caf\\udce9.txt"] == ("unknown", 0)


def test_an_archive_without_a_usable_date_keeps_the_newest_one(catalog, save):
    save({FRIENDS: [friend(1, "Ann")]}, age=100)
    save({FRIENDS: [friend(1, "Anna")]}, age=-86400)
    assert rows(catalog, "friends") == [("Anna", 1)]
    save({FRIENDS: [friend(1, "Old")]}, age=200)
    assert rows(catalog, "friends") == [("Anna", 1)]


@pytest.mark.parametrize("order", [(300, 200, 100), (100, 300, 200), (200, 100, 300)])
def test_the_order_of_imports_does_not_matter(catalog, save, order):
    archives = {
        300: {FRIENDS: [friend(1, "Ann"), friend(2, "Bob")]},
        200: {FRIENDS: [friend(1, "Anna")]},
        100: {GIFTS: [gift("Hi")]},
    }
    for age in order:
        save(archives[age], age=age)
    assert sorted(rows(catalog, "friends")) == [("Anna", 1), ("Bob", 0)]


def test_an_archive_with_the_same_date_is_not_older(catalog, save, monkeypatch):
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    save({FRIENDS: [friend(1, "Ann")]}, age=100)
    save({FRIENDS: [friend(1, "Anna")]}, age=100)
    assert rows(catalog, "friends") == [("Anna", 1)]


def test_equal_entries_are_all_kept(catalog, save):
    pages = {LIKES: [like(1), like(1), like(2)], "likes/photo/likes1.html": [like(1)]}
    save(pages)
    save(pages)
    assert len(rows(catalog, "likes")) == 4


def test_pages_are_read_in_the_order_of_their_numbers(catalog, save):
    save({f"likes/photo/likes{n}.html": [like(n)] for n in (100, 50, 0)})
    urls = [url for (url,) in rows(catalog, "likes", "url")]
    assert urls == [f"{VK}photo1_{n}" for n in (0, 50, 100)]


def test_no_texts_without_index_text(catalog, save):
    pages = {GIFTS: [gift("Verschwiegenes")], FRIENDS: [friend(1, "Ann")]}
    save(pages)
    assert rows(catalog, "gifts", "text") == [("Verschwiegenes",)]
    save(pages, export={"index_text": False})
    assert rows(catalog, "gifts", "title, text, current") == [("Alice", None, 1)]
    save(pages, export={"index_text": False})
    assert rows(catalog, "gifts", "title, text, current") == [("Alice", None, 1)]
    assert rows(catalog, "friends") == [("Ann", 1)]
    assert b"erschwiegenes" not in catalog.path.read_bytes()
    save(pages)  # and back
    assert rows(catalog, "gifts", "text") == [("Verschwiegenes",)]


def test_texts_of_entries_are_removed_without_message_texts(catalog, save):
    save({GIFTS: [gift("Verschwiegenes")]})
    catalog.db.execute("DELETE FROM message_text")
    catalog.commit()
    statements: list[str] = []
    catalog.db.set_trace_callback(statements.append)
    catalog.clear_text()
    catalog.db.set_trace_callback(None)
    assert "VACUUM" in statements  # some builds of SQLite would keep it in free pages
    assert b"erschwiegenes" not in catalog.path.read_bytes()


def test_coverage_names_every_file(catalog, save):
    save(
        {
            FRIENDS: [friend(1, "Ann")],
            GIFTS: [],
            "payments/cards-info.html": [fx.item("x")],
            "profile/new-thing.html": [fx.item("x")],
            "profile/market-goods.html": [],
        }
    )
    assert coverage(catalog) == {
        FRIENDS: ("read", 1),
        GIFTS: ("empty", 0),
        "payments/cards-info.html": ("skipped", 0),
        "profile/new-thing.html": ("unknown", 1),
        "profile/market-goods.html": ("empty", 0),
        "profile/page-info.html": ("read", 1),
        "messages/index-messages.html": ("index", 0),
        "style.css": ("index", 0),
    }


def key(section: str, **parts) -> str:
    return entry_key(Entry(section, **parts))


def test_what_makes_an_entry_the_same():
    same = [
        (key("friends", person_id=1, title="Ann", url="a"), key("friends", person_id=1, title="B")),
        (key("photos", group="1", url="a", album="Old", picture="x"),
         key("photos", group="1", url="a", album="New", picture="y")),
        (key("profile", title="City", text="Minsk"), key("profile", title="City", text="Tbilisi")),
        (key("gifts", person_id=1, title="Ann", date_text=DATE, ts_iso="1"),
         key("gifts", person_id=1, title="Anna", date_text=DATE, ts_iso="2", text="edited")),
        (key("comments", url="a", text="x"), key("comments", url="a", text="y")),
        (key("likes", url="https://vk.com/photo1_1"), key("likes", url="https://vk.ru/photo1_1")),
        (key("gifts", person_id=1, date_text=DATE),
         key("gifts", person_id=1, date_text="4 апр 2022 в 7:05")),  # another language
        (key("gifts", person_id=1, date_text="3 members"), key("gifts", person_id=1)),
    ]  # fmt: skip
    different = [
        (key("photos", group="1", url="a"), key("photos", group="2", url="a")),
        (key("likes", url="https://vk.com/a"), key("likes", url="https://example.com/a")),
        (key("gifts", person_id=1, date_text=DATE), key("gifts", person_id=1, date_text=LATER)),
        (key("gifts", person_id=1, date_text=DATE), key("gifts", person_id=2, date_text=DATE)),
        (key("gifts", title="Ann"), key("gifts", title="Bob")),
        (key("gifts", title="Ann", date_text="30 Feb 2022 at 7:05 am"),
         key("gifts", title="Ann", date_text="31 Feb 2022 at 7:05 am")),
        (key("names", text="A to B"), key("names", text="B to A")),
        (key("music", group="1", title="A"), key("music", group="1", title="B")),
        (key("music", title="A", extra="1"), key("music", title="A", extra="2")),
    ]  # fmt: skip
    assert [a == b for a, b in same] == [True] * len(same)
    assert [a == b for a, b in different] == [False] * len(different)


def test_an_older_catalog_is_upgraded(tmp_path):
    path = tmp_path / "c.sqlite"
    Catalog(path).close()
    db = sqlite3.connect(path)
    db.executescript("DROP TABLE entries; DROP TABLE coverage; PRAGMA user_version = 2;")
    db.execute("INSERT INTO conversations VALUES(1, 'dm', 'Alice')")
    db.commit()
    db.close()
    catalog = Catalog(path)
    assert catalog.totals()["conversations"] == 1 and rows(catalog, "friends") == []
    catalog.close()


def test_status_shows_what_was_read(project, capsys):
    fx.add_sections(project.root / "Archive.zip", {"profile/new-thing.html": [fx.item("x")]})
    assert project.run("index") == 0
    assert "Alice" not in capsys.readouterr().err
    assert project.run("status") == 0
    out = capsys.readouterr().out
    assert "unknown" in out and "profile/new-thing.html" in out


def test_status_names_damaged_pages(project, capsys, monkeypatch):
    def entries(self, name):
        raise indexer.BadExportError("the export is damaged")

    fx.add_sections(project.root / "Archive.zip", {FRIENDS: [friend(1, "Ann")]})
    monkeypatch.setattr(indexer.Sections, "entries", entries)
    assert project.run("index") == 0
    capsys.readouterr()
    assert project.run("status") == 0
    out = capsys.readouterr().out
    assert "damaged" in out and FRIENDS in out


# -- the worker imports each archive once, but an older catalog has no sections ----------


@pytest.fixture
def box(project, monkeypatch) -> Box:
    fx.add_sections(project.root / "Archive.zip")
    return Box(project, monkeypatch)


def forget_sections(box: Box) -> None:
    db = sqlite3.connect(box.root / "state" / "catalog.sqlite")
    db.execute("DELETE FROM entries")
    db.execute("DELETE FROM meta WHERE key = 'sections'")
    db.commit()
    db.close()


def entries(box: Box) -> int:
    return box.project.sql("SELECT COUNT(*) FROM entries")[0][0]


def test_the_last_archive_is_read_again_after_an_upgrade(box):
    now = time.time()
    for age, name in enumerate(("new.zip", "old.zip")):
        os.utime(box.drop(name), (now - age * 100, now - age * 100))
    box.tick()
    box.tick(31)
    expected = entries(box)
    forget_sections(box)
    box.worker = box.new_worker()
    for _ in range(4):
        box.tick(31)
    assert box.commands == [["index"], ["index"]] and box.status["state"] == "idle"
    assert entries(box) == expected > 0
    box.worker = box.new_worker()
    for _ in range(3):
        box.tick(31)
    assert len(box.commands) == 2


def test_an_older_archive_is_not_read_again_in_its_place(box):
    now = time.time()
    os.utime(box.drop("old.zip"), (now - 100, now - 100))
    box.tick()
    box.tick(31)
    new = box.drop("new.zip")
    os.utime(new, (now, now))
    box.tick()
    box.tick(31)
    assert len(box.commands) == 2
    forget_sections(box)
    new.unlink()
    box.worker = box.new_worker()
    for _ in range(3):
        box.tick(31)
    assert len(box.commands) == 2 and box.status["state"] == "idle"


def test_a_failed_second_reading_waits(box, monkeypatch):
    box.drop()
    box.tick()
    box.tick(31)
    forget_sections(box)
    box.worker = box.new_worker()
    original = box.worker._command
    code = ["python3", "-c", "raise SystemExit(5)"]
    monkeypatch.setattr(
        box.worker,
        "_command",
        lambda *a: (original(*a), code)[1] if a[0] == "index" else original(*a),
    )
    box.tick()
    box.tick(31)
    assert (box.status["state"], box.status["error"]) == ("failed", "import")
    tried = len(box.commands)
    box.tick(1)
    assert len(box.commands) == tried


def test_an_upgrade_without_the_archive_is_quiet(box):
    archive: Path = box.drop()
    box.tick()
    box.tick(31)
    forget_sections(box)
    archive.unlink()
    box.worker = box.new_worker()
    box.tick()
    box.tick(31)
    assert len(box.commands) == 1 and box.status["state"] == "idle"
