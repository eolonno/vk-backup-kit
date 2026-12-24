from __future__ import annotations

import http.cookiejar
import json
from http.cookiejar import Cookie
from pathlib import Path

import pytest
import requests

from tests.conftest import jpeg
from vkbackup.config import SessionConfig
from vkbackup.errors import SafetyStop, SessionError
from vkbackup.models import AttachmentRef, Status
from vkbackup.resolvers import (
    DirectMediaResolver,
    Registry,
    ResolverContext,
    VideoResolver,
    VkPageResolver,
)
from vkbackup.resolvers.base import sniff
from vkbackup.resolvers.video import classify_error, external_ref
from vkbackup.session import CHECK_URL, check_login, load_cookies
from vkbackup.throttle import Policy, PoliteClient

IMG = "https://sun9-1.userapi.com/x.jpg?sign=1"
PAGE = "https://vk.com/photo1_2"
DOC = "https://vk.com/doc1_2"
FAST = Policy(0, 0, 0, 2, 0, 0)


def ref(url: str | None, kind: str, category: str = "photo") -> AttachmentRef:
    return AttachmentRef(1, 5, "10", 0, "X", category, url, kind)


@pytest.fixture
def ctx(make_config) -> ResolverContext:
    return ResolverContext(make_config(), PoliteClient(FAST), PoliteClient(FAST))


@pytest.fixture
def work(tmp_path: Path) -> Path:
    path = tmp_path / "w"
    path.mkdir()
    return path


# -- direct links -----------------------------------------------------------------------


def test_direct_photo(web, ctx, work):
    web.add(IMG, jpeg(), Content_Type="image/jpeg")
    out = DirectMediaResolver(ctx).resolve(ref(IMG, "direct"), work)
    assert (out.status, out.ext, out.media_type) == (Status.SPOOLED, "jpg", "image/jpeg")


@pytest.mark.parametrize(
    ("body", "status", "expected"),
    [
        (b"", 404, Status.NOT_FOUND_OR_DENIED),
        (b"", 403, Status.NOT_FOUND_OR_DENIED),
        (b"", 502, Status.RETRYABLE),
        (b"", 200, Status.NOT_A_FILE),
        (b"<!DOCTYPE html><p>error</p>", 200, Status.NOT_A_FILE),
        (b"garbage", 200, Status.NOT_A_FILE),
        (jpeg()[:200], 200, Status.NOT_A_FILE),
    ],
)
def test_direct_failures(web, ctx, work, body, status, expected):
    web.add(IMG, body, status)
    assert DirectMediaResolver(ctx).resolve(ref(IMG, "direct"), work).status == expected


def test_size_limit(web, make_config, work):
    cfg = make_config(fetch={"max_file_mb": 1})
    web.add(IMG, b"x" * (2 << 20))
    out = DirectMediaResolver(ResolverContext(cfg, PoliteClient(FAST))).resolve(
        ref(IMG, "direct"), work
    )
    assert out.status == Status.EXCLUDED


def test_sniff():
    assert sniff(b"\0\0\0\x18ftypqt  ") == ("mov", "video/quicktime")
    assert sniff(b"\0\0\0\x18ftypisom") == ("mp4", "video/mp4")
    assert sniff(b"\0\0\0\x18ftypheic") == ("heic", "image/heic")
    assert sniff(b"RIFF1234WEBP") == ("webp", "image/webp")
    assert sniff(b"what") is None


# -- photo pages ------------------------------------------------------------------------


def photo_page(entry: dict) -> str:
    other = {"method": "users.get", "response": [{"text": "a];\nb"}]}
    cache = json.dumps([other, entry]).replace("/", "\\/")
    return f"<html><script>window.cur.apiPrefetchCache = {cache};\nfoo()</script></html>"


def test_photo_page_picks_the_largest_size(web, ctx, work):
    sizes = [
        {"url": "https://sun9-1.userapi.com/s.jpg", "width": 100, "height": 100},
        {"url": "https://sun9-1.userapi.com/m.jpg", "width": 800, "height": 600},
    ]
    original = {"url": IMG, "width": 4000, "height": 3000}
    entry = {"method": "photos.getById", "response": [{"sizes": sizes, "orig_photo": original}]}
    web.add(PAGE, photo_page(entry), Content_Type="text/html; charset=utf-8")
    web.add(IMG, jpeg())
    assert VkPageResolver(ctx).resolve(ref(PAGE, "vk_photo"), work).path
    assert web.calls == [PAGE, IMG]


def test_api_errors_are_labelled_as_such(web, ctx, work):
    entry = {"method": "photos.getById", "error": {"error_code": 200, "error_msg": "Access denied"}}
    web.add(PAGE, photo_page(entry))
    out = VkPageResolver(ctx).resolve(ref(PAGE, "vk_photo"), work)
    assert out.status == Status.NOT_FOUND_OR_DENIED
    assert out.detail == "VK API error 200: access to album denied"


def test_api_captcha_stops_the_run(web, ctx, work):
    web.add(PAGE, photo_page({"method": "photos.getById", "error": {"error_code": 14}}))
    with pytest.raises(SafetyStop, match="captcha"):
        VkPageResolver(ctx).resolve(ref(PAGE, "vk_photo"), work)


def test_photo_page_without_image(web, ctx, work):
    web.add(PAGE, "<html>nothing</html>")
    assert VkPageResolver(ctx).resolve(ref(PAGE, "vk_photo"), work).status == Status.UNSUPPORTED


# -- documents --------------------------------------------------------------------------


def test_document_page(web, ctx, work):
    file_url = "https://psv4.userapi.com/d/report.pdf?extra=1"
    escaped = file_url.replace("/", "\\/")
    web.add(DOC, f'<html>{{"docUrl":"{escaped}"}}</html>', Content_Type="text/html")
    web.add(file_url, b"%PDF-1.4", Content_Disposition="attachment; filename*=UTF-8''%D1%84.PDF")
    out = VkPageResolver(ctx).resolve(ref(DOC, "vk_doc", "doc"), work)
    assert (out.ext, out.status) == ("pdf", Status.SPOOLED)
    assert web.calls == [DOC, file_url]


def test_document_served_directly(web, ctx, work):
    web.add(DOC, b"PK\x03\x04", Content_Type="application/zip",
            Content_Disposition='attachment; filename="a.zip"')  # fmt: skip
    out = VkPageResolver(ctx).resolve(ref(DOC, "vk_doc", "doc"), work)
    assert (out.ext, out.media_type) == ("zip", "application/zip")


def test_deleted_document(web, ctx, work):
    web.add(DOC, "<html>This file is unavailable or has been deleted.</html>")
    out = VkPageResolver(ctx).resolve(ref(DOC, "vk_doc", "doc"), work)
    assert (out.status, out.detail) == (Status.NOT_FOUND_OR_DENIED, "document deleted")


# -- registry ---------------------------------------------------------------------------


def test_registry_without_session(make_config):
    registry = Registry(ResolverContext(make_config(), PoliteClient(FAST)))
    assert registry.find(ref(IMG, "direct"))
    expected = {
        "none": Status.PLACEHOLDER, "vk_photo": Status.AUTH_REQUIRED,
        "vk_video": Status.AUTH_REQUIRED, "external": Status.EXTERNAL,
        "vk_page": Status.UNSUPPORTED,
    }  # fmt: skip
    for kind, status in expected.items():
        assert registry.find(ref("u", kind)) is None
        assert registry.offline_status(ref("u", kind))[0] == status


# -- videos -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "status"),
    [
        ("ERROR: [vk] 1_2: Video has been removed", Status.NOT_FOUND_OR_DENIED),
        ("ERROR: [vk] 1_2: This video is private", Status.NOT_FOUND_OR_DENIED),
        ("ERROR: No video formats found!", Status.UNSUPPORTED),
        ("ERROR: [vk] 14045_40399: HTTP Error 503: Service Unavailable", Status.RETRYABLE),
        ("ERROR: [vk] 14045_40399: something odd", Status.RETRYABLE),
        ("ERROR: odd failure https://x.example/a?sign=SECRET", Status.RETRYABLE),
    ],
)
def test_video_errors(message, status):
    out = classify_error(message)
    assert out.status == status and "SECRET" not in out.detail


@pytest.mark.parametrize("message", ["Please log in", "HTTP Error 429", "captcha needed"])
def test_video_errors_that_stop(message):
    with pytest.raises(SafetyStop):
        classify_error(message)


def test_video_resolver_with_real_yt_dlp(ctx, work, monkeypatch):
    """Embeds are reported without touching the other site; the VK endpoint is patched."""
    yt_dlp = pytest.importorskip("yt_dlp")
    from yt_dlp.extractor import vk

    seen = {}

    def download_json(self, url, *_args, **_kwargs):
        seen["url"] = url
        return {"payload": ["0", ["x"]]}

    def real_extract(self, url):
        self._download_payload("al_video", "1_2", {"act": "show"})
        return self.url_result("https://www.youtube.com/watch?v=abcdefghijk", "Youtube")

    monkeypatch.setattr(vk.VKIE, "_real_extract", real_extract)
    monkeypatch.setattr(yt_dlp.extractor.common.InfoExtractor, "_download_json", download_json)
    out = VideoResolver(ctx).resolve(ref("https://vk.com/video1_2", "vk_video", "video"), work)
    assert (out.status, out.detail) == (Status.EXTERNAL, "youtube:abcdefghijk")
    assert seen["url"] == "https://vkvideo.ru/al_video.php"


def test_video_errors_feed_the_breaker(make_config, work, monkeypatch):
    yt_dlp = pytest.importorskip("yt_dlp")
    from yt_dlp.extractor import vk

    def real_extract(self, url):
        raise yt_dlp.utils.ExtractorError("HTTP Error 403: Forbidden", expected=True)

    monkeypatch.setattr(vk.VKIE, "_real_extract", real_extract)
    client = PoliteClient(Policy(0, 0, 0, breaker_denied=2))
    resolver = VideoResolver(ResolverContext(make_config(), client, client))
    item = ref("https://vk.com/video1_2", "vk_video", "video")
    assert resolver.resolve(item, work).status == Status.NOT_FOUND_OR_DENIED
    with pytest.raises(SafetyStop, match="possible block"):
        resolver.resolve(item, work)


def test_vk_challenge_stops_instead_of_being_solved(ctx, work, monkeypatch):
    yt_dlp = pytest.importorskip("yt_dlp")
    from types import SimpleNamespace

    monkeypatch.setattr(
        yt_dlp.extractor.common.InfoExtractor,
        "_download_webpage_handle",
        lambda *_a, **_k: ("", SimpleNamespace(url="https://vk.com/challenge.html?hash429=x")),
    )
    from yt_dlp.extractor import vk

    monkeypatch.setattr(
        vk.VKIE, "_real_extract", lambda self, url: self._download_webpage(url, "1_2")
    )
    with pytest.raises(SafetyStop, match="challenge"):
        VideoResolver(ctx).resolve(ref("https://vk.com/video1_2", "vk_video", "video"), work)


def test_vk_redirects_are_not_external():
    info = {"_type": "url", "url": "https://vkvideo.ru/video1_2", "ie_key": "VK"}
    assert external_ref(None, info) is None
    assert external_ref(None, {"id": "1", "formats": []}) is None


# -- session ----------------------------------------------------------------------------

COOKIES = (
    "# Netscape HTTP Cookie File\n"
    ".vk.com\tTRUE\t/\tTRUE\t0\tremixsid\tcookie-secret-value\n"
    ".example.org\tTRUE\t/\tTRUE\t0\tother\tunrelated-value\n"
)


def test_cookies_file(make_config, tmp_path):
    (tmp_path / "c.txt").write_text(COOKIES)
    cookies = load_cookies(make_config(fetch={"session": {"cookies_file": "c.txt"}}).fetch.session)
    assert [c.name for c in cookies] == ["remixsid"]


def test_cookie_errors_do_not_leak(make_config, tmp_path):
    (tmp_path / "c.txt").write_text("remixsid=cookie-secret-value")
    with pytest.raises(SessionError) as error:
        load_cookies(make_config(fetch={"session": {"cookies_file": "c.txt"}}).fetch.session)
    assert "secret" not in str(error.value)
    with pytest.raises(SessionError, match="no session configured"):
        load_cookies(make_config().fetch.session)


def test_browser_cookies(make_config, monkeypatch):
    cookies = pytest.importorskip("yt_dlp.cookies")
    cookie = Cookie(0, "remixsid", "v" * 9, None, False, ".vk.ru", True, True, "/", True,
                    True, None, False, None, None, {})  # fmt: skip
    seen = []
    monkeypatch.setattr(
        cookies, "extract_cookies_from_browser", lambda *a: seen.append(a) or [cookie]
    )
    session = make_config(fetch={"session": {"browser": "firefox", "profile": "p"}}).fetch.session
    assert load_cookies(session) == [cookie] and seen == [("firefox", "p")]


def test_login_check(web):
    web.add(CHECK_URL, "<html>feed</html>")
    check_login(PoliteClient(FAST))


def test_login_check_redirect(web):
    web.add(CHECK_URL, status=302, Location="https://login.vk.ru/?to=x")
    with pytest.raises(SafetyStop, match="not logged in"):
        check_login(PoliteClient(FAST))
    assert web.calls == [CHECK_URL]


def test_login_check_offline(web):
    web.routes[CHECK_URL] = [requests.ConnectionError("boom")]
    with pytest.raises(SessionError, match="cannot reach"):
        check_login(PoliteClient(FAST))


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (PermissionError(13, "Permission denied"), "no permission"),
        (http.cookiejar.LoadError("line with SECRET"), "not a Netscape"),
    ],
)
def test_a_cookies_file_that_cannot_be_read(tmp_path, monkeypatch, error, message):
    def fail(*_args, **_more):
        raise error

    monkeypatch.setattr(http.cookiejar.MozillaCookieJar, "load", fail)
    with pytest.raises(SessionError, match=message) as caught:
        load_cookies(SessionConfig(cookies_file=tmp_path / "cookies.txt"))
    assert "SECRET" not in str(caught.value)
