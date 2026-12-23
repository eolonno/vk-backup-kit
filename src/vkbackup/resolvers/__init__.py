"""Resolvers turn an attachment reference into a downloaded file (or a clear reason)."""

from __future__ import annotations

from vkbackup import plugins
from vkbackup.models import AttachmentRef, Status
from vkbackup.resolvers.base import Resolver, ResolverContext
from vkbackup.resolvers.direct import DirectMediaResolver
from vkbackup.resolvers.video import VideoResolver
from vkbackup.resolvers.vkpage import VkPageResolver

BUILTIN: tuple[type[Resolver], ...] = (DirectMediaResolver, VkPageResolver, VideoResolver)


class Registry:
    """Finds the resolver for a reference. Plugins are asked before the built-ins."""

    def __init__(self, ctx: ResolverContext) -> None:
        self.has_session = ctx.session_client is not None
        self._resolvers: list[Resolver] = []
        self._locked: list[type[Resolver]] = []  # would match, but need a session
        extra = plugins.load_all(plugins.RESOLVER_GROUP, Resolver)  # type: ignore[type-abstract]
        for cls in (*extra, *BUILTIN):
            if cls.needs_session and not self.has_session:
                self._locked.append(cls)
            else:
                self._resolvers.append(cls(ctx))

    def find(self, ref: AttachmentRef) -> Resolver | None:
        return next((r for r in self._resolvers if r.matches(ref)), None)

    def offline_status(self, ref: AttachmentRef) -> tuple[Status, str]:
        """Outcome for a reference that no active resolver handles. No request is made."""
        if ref.url_kind == "none":
            return Status.PLACEHOLDER, "the export contains no link"
        if any(cls.matches(ref) for cls in self._locked):
            return Status.AUTH_REQUIRED, "needs a logged-in session (fetch --session)"
        if ref.url_kind == "external":
            return Status.EXTERNAL, "hosted outside VK"
        return Status.UNSUPPORTED, "a VK page without a downloadable file"


__all__ = [
    "BUILTIN",
    "DirectMediaResolver",
    "Registry",
    "Resolver",
    "ResolverContext",
    "VideoResolver",
    "VkPageResolver",
]
