"""Direct CDN links. They work without a login."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar
from urllib.parse import unquote, urlsplit

from vkbackup.models import AttachmentRef, Outcome
from vkbackup.resolvers.base import Resolver, failure, inspect_file

_EXPECT = {"photo": "image", "voice": "audio"}


class DirectMediaResolver(Resolver):
    name = "direct"
    url_kinds: ClassVar[frozenset[str]] = frozenset({"direct"})

    def resolve(self, ref: AttachmentRef, workdir: Path) -> Outcome:
        url = ref.url or ""
        dest = workdir / "media"
        got = self.ctx.client.download(url, dest, max_bytes=self.ctx.max_bytes)
        return failure(got) or inspect_file(
            dest,
            name=unquote(urlsplit(url).path),
            content_type=got.content_type,
            expect=_EXPECT.get(ref.category, ""),
        )
