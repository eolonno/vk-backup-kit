from __future__ import annotations

import base64
import errno
import os
import tracemalloc
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest
from lxml import etree

from tests import fake_export as fx
from vkbackup import export as export_module
from vkbackup.catalog import Catalog
from vkbackup.errors import BadExportError, ExportError
from vkbackup.export import (
    Message,
    VkExport,
    categorize,
    classify_url,
    conversation_kind,
    infer_timezone,
    open_export,
    parse_timestamp,
)

TZ = timezone(timedelta(hours=3))


@pytest.mark.parametrize(
    ("text", "iso"),
    [
        ("Alice, at 8:21:08 pm on 17 Aug 2018", "2018-08-17T20:21:08+03:00"),
        ("12:00:01 am on 1 Jan 2019", "2019-01-01T00:00:01+03:00"),
        ("12:30:00 pm on 1 Jan 2019", "2019-01-01T12:30:00+03:00"),
        ("Алиса, 17 авг 2018 в 20:21:08", "2018-08-17T20:21:08+03:00"),
        ("3 мая 2018 в 9:05:00", "2018-05-03T09:05:00+03:00"),
        ("8:00:00 am on 31 Feb 2018", None),
        ("no date", None),
    ],
)
def test_parse_timestamp(text, iso):
    assert parse_timestamp(text, TZ)[1] == iso


@pytest.mark.parametrize(
    ("description", "url", "category", "kind"),
    [
        ("Photo", "https://sun9-1.userapi.com/x.jpg?size=1", "photo", "direct"),
        ("Photo", "https://sun1.vkuserphoto.ru/x?size=1", "photo", "direct"),
        ("Photo", "https://vk.ru/photo1_2", "photo", "vk_photo"),
        ("Photo", "https://notuserapi.com/x", "photo", "external"),
        ("File", "https://vk.com/doc-1_2?hash=x", "doc", "vk_doc"),
        ("File", "https://psv4.userapi.com/audiomsg/x.ogg", "voice", "direct"),
        ("Video", "https://vk.com/video-1_2", "video", "vk_video"),
        ("Clip", "https://vk.com/clip-1_2", "video", "vk_video"),
        ("Video", "https://vkvideo.ru/video-1_2", "video", "vk_video"),
        ("Video", "https://vk.com/feed?z=video1_2", "video", "vk_video"),
        ("Wall post", "https://vk.com/wall-1_2", "wall", "vk_page"),
        ("Link", "https://example.org/a.jpg", "link", "external"),
        ("Link", "http://[broken", "link", "external"),
        ("3 attached messages", None, "forward", "none"),
        ("Sticker", None, "sticker", "none"),
        ("Фотография", None, "photo", "none"),
        ("Something new", None, "other", "none"),
    ],
)
def test_classification(description, url, category, kind):
    assert categorize(description, url) == category
    assert classify_url(url, category) == kind


def test_conversation_kinds():
    assert conversation_kind(1, 1) == "self"
    assert conversation_kind(5, 1) == "dm"
    assert conversation_kind(2_000_000_005, 1) == "group"
    assert conversation_kind(-5, 1) == "community"


def test_reads_the_whole_export(archive):
    with open_export(archive) as source:
        export = VkExport(source, TZ)
        assert export.owner.user_id == fx.OWNER and export.owner.name == "Olga Owner"
        assert export.titles()[fx.ALICE] == "Alice Example"
        first, own, third = export.messages(f"messages/{fx.ALICE}/messages0.html")
    assert (first.sender_id, first.sender_name, first.is_self) == (fx.ALICE, "Alice Example", False)
    assert (own.sender_id, own.sender_name, own.is_self) == (fx.OWNER, "Olga Owner", True)
    assert [a.ord for a in third.attachments] == [0, 1, 2, 3, 4]
    assert [a.url_kind for a in third.attachments] == [
        "vk_photo", "vk_doc", "vk_video", "none", "none",
    ]  # fmt: skip


def test_cp1251_community_sender_and_paging(tmp_path):
    many = [fx.Msg(i, "8:00:00 am on 4 Mar 2019", sender=-5, name="Клуб") for i in range(120)]
    path = fx.build(tmp_path / "x.zip", {-5: ("Клуб", many)})
    with open_export(path) as source:
        export = VkExport(source, TZ, owner_name="Custom")
        assert export.owner.name == "Custom"
        assert [p[1] for p in export.pages] == [0, 50, 100]
        messages = [m for _, _, name in export.pages for m in export.messages(name)]
    assert len({m.msg_id for m in messages}) == 120
    assert messages[0].sender_id == -5 and messages[0].sender_name == "Клуб"


def test_unpacked_folder_works_like_the_zip(archive, tmp_path):
    folder = tmp_path / "unpacked"
    zipfile.ZipFile(archive).extractall(folder)
    with open_export(folder) as source:
        export = VkExport(source, TZ)
        assert export.titles()[-77] == "News"
        assert infer_timezone(export) is None


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root reads all")
@pytest.mark.parametrize(
    ("name", "shown"),
    [("messages", "messages"), ("messages/2002", "messages"), ("photos", "photos"),
     (".Trash-1000/files", ".Trash-1000"), ("2002", None), ("-2002/x", None), (".", None)],
)  # fmt: skip
def test_a_folder_without_permission_is_not_left_out(archive, tmp_path, name, shown):
    folder = tmp_path / "unpacked"
    zipfile.ZipFile(archive).extractall(folder)
    closed = folder / name
    closed.mkdir(parents=True, exist_ok=True)
    closed.chmod(0)
    try:
        with (
            open_export(folder) as source,
            pytest.raises(ExportError, match="of the export cannot be read") as error,
        ):
            VkExport(source, TZ)
    finally:
        closed.chmod(0o700)
    assert not isinstance(error.value, BadExportError)  # it can work the next time
    assert "2002" not in str(error.value)  # the number of a chat
    where = f"the folder {shown!r}" if shown else "a folder"
    assert str(error.value).startswith(f"{where} of the export cannot be read: ")


def test_an_unpacked_folder_has_the_same_names_as_the_zip(archive, tmp_path):
    folder = tmp_path / "unpacked"
    zipfile.ZipFile(archive).extractall(folder)
    (folder / "empty").mkdir()
    with open_export(folder) as unpacked, open_export(archive) as packed:
        assert sorted(unpacked.names()) == sorted(packed.names())


def test_infers_the_timezone(archive):
    with open_export(archive) as source:
        assert infer_timezone(VkExport(source, TZ)) == "UTC+03:00"


def test_rejects_other_files(tmp_path):
    with pytest.raises(ExportError, match="not found"):
        open_export(tmp_path / "none.zip")
    (tmp_path / "x.zip").write_text("no zip")
    with pytest.raises(ExportError, match="cannot open"):
        open_export(tmp_path / "x.zip")
    (tmp_path / "dir").mkdir()
    with pytest.raises(ExportError, match="no messages"):
        VkExport(open_export(tmp_path / "dir"), TZ)


@pytest.mark.parametrize(
    ("html", "text"),
    [
        ("Привет, мир!", "Привет, мир!"),
        ("one<br>two<br/><br>four", "one\ntwo\n\nfour"),
        ("  spaces \n and\n breaks <br> next ", "spaces and breaks\nnext"),
        ("Ура 🎉👩‍💻", "Ура 🎉👩‍💻"),
        ("&lt;script&gt;alert(1)&lt;/script&gt; &amp;", "<script>alert(1)</script> &"),
        ('see <a href="https://example.org/a">example.org/a</a> now', "see example.org/a now"),
        ('hi <img class="emoji" alt="😀"> there', "hi 😀 there"),
        ("", ""),
    ],
)
def test_message_text(tmp_path, html, text):
    """The body without header and attachments; line breaks survive."""
    message = fx.Msg(
        1, "8:00:00 am on 4 Mar 2019", attachments=[("Photo", "https://vk.com/photo1_2")]
    )
    message.text = html
    path = fx.build(tmp_path / "x.zip", {fx.ALICE: ("Alice", [message])})
    with open_export(path) as source:
        export = VkExport(source, TZ)
        (parsed,) = export.messages(f"messages/{fx.ALICE}/messages0.html")
    assert parsed.text == text and len(parsed.attachments) == 1


def test_service_text_next_to_attachments_is_kept():
    from lxml import html as lhtml

    from vkbackup.export import message_text

    node = lhtml.fromstring(
        '<div class="message"><div class="message__header">Alice</div><div>'
        '<div class="kludges"><a href="#">Alice</a> created the chat'
        '<div class="attachment"><div class="attachment__description">Photo</div></div>'
        "</div></div></div>"
    )
    assert message_text(node) == "Alice created the chat"


def test_a_damaged_page_means_a_bad_export(tmp_path):
    path = tmp_path / "Archive.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("messages/1/messages0.html", "x" * 1000)
    path.write_bytes(path.read_bytes().replace(b"x" * 1000, b"y" * 1000))
    with open_export(path) as source, pytest.raises(BadExportError, match="damaged"):
        source.read("messages/1/messages0.html")


def test_an_archive_with_a_password_is_a_bad_export(tmp_path):
    path = tmp_path / "Archive.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("messages/1/messages0.html", "x")
    data = bytearray(path.read_bytes())
    data[6] |= 1  # the "encrypted" flag, in the file header and in the directory
    data[data.index(b"PK\x01\x02") + 8] |= 1
    path.write_bytes(data)
    with open_export(path) as source, pytest.raises(BadExportError, match="has a password"):
        source.read("messages/1/messages0.html")


def test_a_page_that_unpacks_to_too_much_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(export_module, "_MAX_PAGE", 1000)
    path = tmp_path / "Archive.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("fits.html", "x" * 1000)
        archive.writestr("bomb.html", "x" * 1001)
    with open_export(path) as source:
        assert len(source.read("fits.html")) == 1000
        with pytest.raises(BadExportError, match="too large"):
            source.read("bomb.html")


def test_a_page_with_a_false_size_does_not_fill_the_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(export_module, "_MAX_PAGE", 100_000)
    path = tmp_path / "Archive.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("bomb.html", b"x" * 50_000_000)
    size = (50_000_000).to_bytes(4, "little")
    data = path.read_bytes()
    assert data.count(size) == 2  # in the file header and in the directory
    path.write_bytes(data.replace(size, (1000).to_bytes(4, "little")))
    with open_export(path) as source:
        tracemalloc.start()
        try:
            with pytest.raises(BadExportError):
                source.read("bomb.html")
            assert tracemalloc.get_traced_memory()[1] < 5_000_000
        finally:
            tracemalloc.stop()


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_an_unusual_compression_is_refused(tmp_path, method):
    """VK does not use them, and bzip2 unpacks a lot at once."""
    path = tmp_path / "Archive.zip"
    with zipfile.ZipFile(path, "w", method) as archive:
        archive.writestr("a.html", "x")
    with open_export(path) as source, pytest.raises(BadExportError, match="compression"):
        source.read("a.html")


def test_a_page_that_the_parser_refuses_means_a_bad_export(tmp_path, monkeypatch):
    def refuse(_text):
        raise etree.XMLSyntaxError("too long", 1, 1, 1)

    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with open_export(path) as source:
        monkeypatch.setattr(export_module.lhtml, "document_fromstring", refuse)
        with pytest.raises(BadExportError, match="cannot be read"):
            VkExport(source, TZ)


def test_a_page_with_too_many_elements_is_a_bad_export(tmp_path, monkeypatch):
    class Page:
        def xpath(self, _path, **_options):
            raise export_module.etree.XPathEvalError("Memory allocation failed")

    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with open_export(path) as source:
        export = VkExport(source, TZ)
        monkeypatch.setattr(export_module.lhtml, "document_fromstring", lambda _text: Page())
        reads = (export.titles, export._profile_name, export._owner_id)
        for read in (*reads, lambda: export.messages(export.pages[0][2])):
            with pytest.raises(BadExportError, match="cannot be read"):
                read()


def test_a_found_text_does_not_keep_its_page_in_memory():
    page = export_module.lhtml.document_fromstring('<a href="x">y</a>')
    for text in export_module._find(page, "//a/@href | //a/text()"):
        assert type(text) is str  # not one that knows its element


@pytest.mark.parametrize("bad", ["x", None, [], float("inf"), float("nan")])
def test_a_damaged_account_id_is_a_bad_export(tmp_path, monkeypatch, bad):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with open_export(path) as source:
        monkeypatch.setattr(VkExport, "_page_meta", lambda _self: iter([("a", {"user_id": bad})]))
        with pytest.raises(BadExportError, match="account id"):
            VkExport(source, TZ)
        pages = [("a", {"user_id": bad}), ("b", {"user_id": "5"})]
        monkeypatch.setattr(VkExport, "_page_meta", lambda _self: iter(pages))
        assert VkExport(source, TZ).owner.user_id == 5


@pytest.mark.parametrize("bad", [1e300, -1e300, 10**30, float("inf"), float("nan")])
def test_a_damaged_time_is_no_help_for_the_time_zone(tmp_path, monkeypatch, bad):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with open_export(path) as source:
        export = VkExport(source, TZ)
        monkeypatch.setattr(source, "mtime", lambda _name: datetime(2026, 1, 1))
        monkeypatch.setattr(export, "_page_meta", lambda: iter([("a", {"time_current": bad})]))
        assert export_module.infer_timezone(export) is None


@pytest.mark.parametrize(
    "bad", [True, 5.9, 0, -5, "0", "-5", " 5", "", 2**63, "9" * 30, "9" * 5000]
)
def test_only_a_whole_number_is_an_account_id(tmp_path, monkeypatch, bad):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    pages = [("a", {"user_id": bad}), ("b", {"user_id": 2**63 - 1})]
    monkeypatch.setattr(VkExport, "_page_meta", lambda _self: iter(pages))
    with open_export(path) as source:
        assert VkExport(source, TZ).owner.user_id == 2**63 - 1


def test_deeply_nested_page_data_is_skipped(tmp_path, monkeypatch):
    nested = base64.urlsafe_b64encode(b"[" * 200_000).decode()
    monkeypatch.setattr(fx, "META", f'<meta name="jd" content="{nested}">')
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with open_export(path) as source:
        assert VkExport(source, TZ).owner.user_id == fx.OWNER


@pytest.mark.parametrize("digits", [19, 30, 5000])
@pytest.mark.parametrize(("sign", "kind"), [(1, b"id"), (-1, b"club")])
def test_a_sender_with_an_impossible_number_keeps_the_name(tmp_path, digits, sign, kind):
    sender = sign * int("9" * 18)
    message = fx.Msg(1, "7:00:00 am on 4 Apr 2022", sender=sender, name="Alice")
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [message])})
    with open_export(path) as source:
        export = VkExport(source, TZ)
        read = source.read
        assert export.messages(export.pages[0][2])[0].sender_id == sender
        source.read = lambda name: read(name).replace(kind + b"9" * 18, kind + b"9" * digits)
        (found,) = export.messages(export.pages[0][2])
        assert (found.sender_id, found.sender_name, found.text) == (None, "Alice", "text")


@pytest.mark.parametrize(
    ("name", "what"),
    [(f"messages/{'9' * 30}/messages0.html", "chat"),
     (f"messages/-{'9' * 19}/messages0.html", "chat"),
     (f"messages/2002/messages{'9' * 5000}.html", "page")],
)  # fmt: skip
def test_an_impossible_chat_number_is_a_bad_export(tmp_path, name, what):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr(name, fx.page([]))
    with (
        open_export(path) as source,
        pytest.raises(BadExportError, match=f"a {what} with an impossible number"),
    ):
        VkExport(source, TZ)


def test_a_title_with_an_impossible_chat_number_is_ignored(tmp_path):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with open_export(path) as source:
        export = VkExport(source, TZ)
        read = source.read
        more = f'<a href="{"9" * 5000}/messages0.html">Bob</a></body>'.encode()
        source.read = lambda name: read(name).replace(b"</body>", more)
        assert export.titles() == {fx.ALICE: "Alice"}


def test_the_time_zone_comes_from_the_first_good_page(tmp_path, monkeypatch):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with open_export(path) as source:
        export = VkExport(source, TZ)
        pages = [("a", {"time_current": 1e300}), ("b", {"time_current": fx.TIME_CURRENT})]
        monkeypatch.setattr(source, "mtime", lambda _name: datetime(*fx.ZIP_TIME))
        monkeypatch.setattr(export, "_page_meta", lambda: iter(pages))
        assert export_module.infer_timezone(export) == "UTC+03:00"


@pytest.mark.parametrize(
    ("msg_id", "seq"), [("7", 7), ("-7", 0), ("9" * 19, 0), ("9" * 5000, 0), ("x", 0), ("", 0)]
)
def test_the_number_of_a_message_orders_it_if_it_is_possible(tmp_path, msg_id, seq):
    message = Message(fx.ALICE, msg_id, None, None, fx.ALICE, "Alice", False, "hello")
    with closing(Catalog(tmp_path / "catalog.sqlite")) as catalog:
        catalog.add_messages([message])
        rows = catalog.db.execute("SELECT msg_id, seq FROM messages").fetchall()
    assert [tuple(row) for row in rows] == [(msg_id, seq)]


def test_pages_are_read_in_the_order_of_their_numbers(tmp_path):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    with zipfile.ZipFile(path, "a") as archive:
        for name in ("2002/messages100", "2002/messages50", "-5/messages0"):
            archive.writestr(f"messages/{name}.html", fx.page([]))
    with open_export(path) as source:
        pages = [(peer, page) for peer, page, _name in VkExport(source, TZ).pages]
    assert pages == [(-5, 0), (2002, 0), (2002, 50), (2002, 100)]


def test_text_before_the_header_is_not_part_of_a_message():
    node = export_module.lhtml.fragment_fromstring("<div>before<div>header</div>after</div>")
    assert export_module.message_text(node) == "after"
    assert export_module.body_text(node) == "before\nheader\nafter"


@pytest.mark.parametrize("description", ["File", "Audio file", "Photo", "Link"])
def test_a_broken_link_does_not_block_the_archive(tmp_path, description):
    message = fx.Msg(1, "7:00:00 am on 4 Apr 2022", attachments=[(description, "http://[x")])
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [message])})
    with open_export(path) as source:
        export = VkExport(source, TZ)
        ((found,),) = (m.attachments for m in export.messages(export.pages[0][2]))
    assert (found.type, found.url, found.url_kind) == (description, "http://[x", "external")


def damage_directory(path, offset: int, value: bytes) -> None:
    """Changes the first entry in the list of files at the end of a ZIP file."""
    data = bytearray(path.read_bytes())
    start = data.index(b"PK\x01\x02") + offset
    data[start : start + len(value)] = value
    path.write_bytes(data)


def test_an_unknown_zip_version_is_a_bad_export(tmp_path):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    damage_directory(path, 6, b"\xff\x00")  # the version that is needed to unpack it
    with pytest.raises(BadExportError, match="cannot open export"):
        open_export(path)


def test_a_wrong_start_of_the_file_list_is_a_bad_export(tmp_path):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    data = bytearray(path.read_bytes())
    end = data.rindex(b"PK\x05\x06")
    data[end + 12 : end + 16] = (len(data) * 2).to_bytes(4, "little")  # the size of the list
    path.write_bytes(data)
    with pytest.raises(BadExportError, match="cannot open export"):
        open_export(path)


@pytest.mark.parametrize("code", [errno.EINVAL, errno.EIO])
def test_a_failing_disk_is_not_a_bad_export(tmp_path, monkeypatch, code):
    """The archive can be fine, so the worker has to try it again."""

    def fail(_path):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(export_module, "ZipSource", fail)
    with pytest.raises(ExportError) as error:
        open_export(tmp_path / "Archive.zip")
    assert not isinstance(error.value, BadExportError)


def test_a_page_before_the_start_of_the_file_is_a_bad_export(tmp_path):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    data = bytearray(path.read_bytes())
    end = data.rindex(b"PK\x05\x06")
    start = int.from_bytes(data[end + 16 : end + 20], "little")
    data[end + 16 : end + 20] = (start + 2000).to_bytes(4, "little")  # where the list starts
    path.write_bytes(data)
    with pytest.raises(BadExportError), open_export(path) as source:
        source.read(source.names()[0])


@pytest.mark.parametrize("name", [b"\xff\xfe", b"xx"])
def test_a_page_with_another_name_inside_is_a_bad_export(tmp_path, name):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    data = bytearray(path.read_bytes())
    data[6:8] = b"\x00\x08"  # of the first file: the name is UTF-8
    data[30:32] = name
    path.write_bytes(data)
    with open_export(path) as source, pytest.raises(BadExportError, match="damaged") as error:
        for page in source.names():
            source.read(page)
    assert "messages" not in str(error.value)  # names of pages have numbers of chats


def test_a_broken_file_name_is_a_bad_export(tmp_path):
    path = fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice", [])})
    damage_directory(path, 8, b"\x00\x08")  # the names are UTF-8
    damage_directory(path, 46, b"\xff\xfe")  # and this one is not
    with pytest.raises(BadExportError, match="cannot open export"):
        open_export(path)
