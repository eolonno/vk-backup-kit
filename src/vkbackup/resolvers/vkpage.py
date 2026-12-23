"""Photo and document pages on vk.com / vk.ru. They need a logged-in session."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from email.message import Message
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import unquote, urlsplit

from vkbackup.models import AttachmentRef, Outcome, Status
from vkbackup.resolvers.base import Resolver, failure, inspect_file
from vkbackup.throttle import Fetched, PoliteClient

# VK API error codes. They arrive inside a page that is itself HTTP 200.
VK_API_ERRORS = {
    7: "permission denied",
    15: "access denied",
    18: "page deleted or blocked",
    30: "private profile",
    100: "invalid parameters",
    200: "access to album denied",
    201: "access to audio denied",
    203: "access to group denied",
}
_STOP_ERRORS = {5: "login no longer valid", 9: "flood control", 14: "captcha needed"}
_RETRY_ERRORS = {1: "unknown error", 6: "too many requests per second", 10: "internal error"}

_CACHE_RE = re.compile(r"apiPrefetchCache\s*=\s*(?=\[)")
_DOC_URL_RE = re.compile(r'"docUrl"\s*:\s*("(?:[^"\\]|\\.)*")')
_GONE_MARKERS = ("file is unavailable or has been deleted", "файл недоступен или удал")


def prefetch_entries(page: str) -> Iterator[dict[str, Any]]:
    """Entries of ``window.cur.apiPrefetchCache``, wherever they are on the page."""
    for match in _CACHE_RE.finditer(page):
        try:
            entries, _end = json.JSONDecoder().raw_decode(page, match.end())
        except ValueError:
            continue
        yield from (e for e in entries if isinstance(e, dict))


def largest_photo_url(response: Any) -> str | None:
    items = response.get("items", []) if isinstance(response, dict) else response or []
    sizes = [
        size
        for item in items
        for size in (item.get("orig_photo"), *(item.get("sizes") or []))
        if size and size.get("url")
    ]
    if not sizes:
        return None
    best = max(sizes, key=lambda s: (s.get("width") or 0) * (s.get("height") or 0))
    return str(best["url"])


def download_name(got: Fetched) -> str:
    """File name from Content-Disposition, falling back to the URL path."""
    if disposition := got.headers.get("content-disposition"):
        message = Message()
        message["Content-Disposition"] = disposition
        if name := message.get_filename():
            return unquote(name)
    return unquote(urlsplit(got.url).path.rsplit("/", 1)[-1])


class VkPageResolver(Resolver):
    name = "vk-page"
    url_kinds: ClassVar[frozenset[str]] = frozenset({"vk_photo", "vk_doc"})
    needs_session = True

    @property
    def _session(self) -> PoliteClient:
        if self.ctx.session_client is None:
            raise RuntimeError("VkPageResolver used without a session")
        return self.ctx.session_client

    def resolve(self, ref: AttachmentRef, workdir: Path) -> Outcome:
        fetch = self._photo if ref.url_kind == "vk_photo" else self._doc
        return fetch(ref.url or "", workdir / "media")

    def _photo(self, url: str, dest: Path) -> Outcome:
        page = self._session.get(url)
        if failed := failure(page):
            return failed
        for entry in prefetch_entries(page.text):
            if entry.get("method") != "photos.getById":
                continue
            if error := entry.get("error"):
                return self._api_error(error)
            if image_url := largest_photo_url(entry.get("response")):
                # The image itself is on the public CDN, so the session is not needed.
                got = self.ctx.client.download(image_url, dest, max_bytes=self.ctx.max_bytes)
                return failure(got) or inspect_file(dest, expect="image")
        return Outcome(Status.UNSUPPORTED, http_status=200, detail="no image link on photo page")

    def _api_error(self, error: dict[str, Any]) -> Outcome:
        code = error.get("error_code")
        if code in _STOP_ERRORS:
            self._session.stop(f"VK API error {code}: {_STOP_ERRORS[code]}")
        if code in _RETRY_ERRORS:
            return Outcome(Status.RETRYABLE, detail=f"VK API error {code}: {_RETRY_ERRORS[code]}")
        reason = VK_API_ERRORS.get(code or 0) or str(error.get("error_msg", "unknown"))[:80]
        return Outcome(Status.NOT_FOUND_OR_DENIED, detail=f"VK API error {code}: {reason}")

    def _doc(self, url: str, dest: Path) -> Outcome:
        got = self._session.download(url, dest, max_bytes=self.ctx.max_bytes)
        if failed := failure(got):
            return failed
        if got.is_html:
            page = dest.read_bytes()[: 4 << 20].decode("utf-8", errors="replace")
            if any(marker in page.lower() for marker in _GONE_MARKERS):
                return Outcome(Status.NOT_FOUND_OR_DENIED, detail="document deleted")
            match = _DOC_URL_RE.search(page)
            if not match:
                return Outcome(Status.UNSUPPORTED, detail="no file link on document page")
            got = self._session.download(json.loads(match[1]), dest, max_bytes=self.ctx.max_bytes)
            if failed := failure(got):
                return failed
        return inspect_file(dest, name=download_name(got), content_type=got.content_type)
