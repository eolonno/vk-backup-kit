"""VK videos through yt-dlp (optional dependency)."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlsplit

from vkbackup.errors import SafetyStop
from vkbackup.logs import redact
from vkbackup.models import AttachmentRef, Outcome, Status, clean_ext
from vkbackup.resolvers.base import Resolver, ResolverContext

log = logging.getLogger("vkbackup.video")

_VK_HOSTS = ("vk.com", "vk.ru", "vkvideo.ru")
_FORBIDDEN = "HTTP 403"
_ERRORS: tuple[tuple[str, Status, str], ...] = (
    (r"\bhttp error 5\d\d\b|timed out|service unavailable", Status.RETRYABLE, "server error"),
    (r"removed|not found|deleted|unavailable", Status.NOT_FOUND_OR_DENIED, "video removed"),
    (r"\bhttp error 403\b", Status.NOT_FOUND_OR_DENIED, _FORBIDDEN),
    (r"restricted|private|access", Status.NOT_FOUND_OR_DENIED, "access restricted"),
    (r"unsupported url|no video formats", Status.UNSUPPORTED, "no downloadable video"),
)
_STOP_LOGIN = re.compile(r"log ?in|sign in|authori[sz]|registered users")
_STOP_THROTTLE = re.compile(r"captcha|\b429\b|too many requests|challenge")


def patch_yt_dlp() -> None:
    """Adjust yt-dlp's VK extractor.

    * It posts to vk.com, but sessions created on vk.ru are only valid on the .ru hosts.
    * It solves VK's JavaScript challenge. We stop instead: a challenge means slow down.
    """
    from yt_dlp.extractor import vk
    from yt_dlp.extractor.common import InfoExtractor
    from yt_dlp.utils import ExtractorError, clean_html, urlencode_postdata

    def download_payload(self: Any, path: str, video_id: str, data: Any, fatal: bool = True) -> Any:
        endpoint = f"https://vkvideo.ru/{path}.php"
        code, payload = self._download_json(
            endpoint,
            video_id,
            data=urlencode_postdata({**data, "al": 1}),
            fatal=fatal,
            headers={"Referer": endpoint, "X-Requested-With": "XMLHttpRequest"},
        )["payload"]
        if code == "3":
            self.raise_login_required()
        elif code == "8":
            raise ExtractorError(clean_html(payload[0][1:-1]), expected=True)
        return payload

    def download_webpage_handle(self: Any, *args: Any, **kwargs: Any) -> Any:
        response = InfoExtractor._download_webpage_handle(self, *args, **kwargs)
        if response and urlsplit(response[1].url).path == "/challenge.html":
            raise SafetyStop("VK returned a challenge page")
        return response

    vk.VKBaseIE._download_payload = download_payload
    vk.VKBaseIE._download_webpage_handle = download_webpage_handle


class _Logger:
    """Routes yt-dlp output into our (redacted) debug log."""

    def debug(self, message: str) -> None:
        log.debug("yt-dlp: %s", message)

    info = warning = error = debug


def classify_error(message: str) -> Outcome:
    """Map a yt-dlp error message. Raises SafetyStop for login walls and throttling."""
    text = message.lower()
    if _STOP_THROTTLE.search(text):
        raise SafetyStop("VK throttled the video request or asked for a captcha")
    if _STOP_LOGIN.search(text):
        raise SafetyStop("VK asks for a login (session expired or different public IP)")
    for pattern, status, detail in _ERRORS:
        if re.search(pattern, text):
            return Outcome(status, detail=detail)
    return Outcome(Status.RETRYABLE, detail=redact(message)[:160])


def external_ref(ydl: Any, info: dict[str, Any]) -> str | None:
    """'youtube:<id>' if VK only embeds a video from another site."""
    if info.get("_type") not in ("url", "url_transparent"):
        return None
    url = str(info.get("url") or "")
    host = urlsplit(url).hostname or ""
    if any(host == h or host.endswith(f".{h}") for h in _VK_HOSTS):
        return None
    provider = str(info.get("ie_key") or host or "unknown")
    try:
        video_id = info.get("id") or ydl.get_info_extractor(provider).get_temp_id(url)
    except Exception:
        video_id = None
    return f"{provider.lower()}:{video_id or '?'}"


def is_playable(path: Path) -> bool:
    """False if ffprobe is installed and cannot read the container."""
    if shutil.which("ffprobe") is None:
        return True
    command = ["ffprobe", "-v", "error", "-show_entries", "format=format_name", str(path)]
    return subprocess.run(command, capture_output=True, check=False).returncode == 0


class VideoResolver(Resolver):
    name = "video"
    url_kinds: ClassVar[frozenset[str]] = frozenset({"vk_video"})
    needs_session = True

    def __init__(self, ctx: ResolverContext) -> None:
        super().__init__(ctx)
        self._yt_dlp: Any = None
        try:
            import yt_dlp
        except ImportError:
            log.warning(
                "yt-dlp is not installed, videos are skipped: pip install 'vk-backup-kit[video]'"
            )
        else:
            patch_yt_dlp()
            self._yt_dlp = yt_dlp

    def _options(self, workdir: Path) -> dict[str, Any]:
        cfg = self.ctx.config.fetch
        merge = shutil.which("ffmpeg") is not None
        options = {
            "outtmpl": str(workdir / "video.%(ext)s"),
            "format": "bv*+ba/b" if merge else "b",
            "merge_output_format": "mp4/mkv",
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
            "cachedir": False,
            "sleep_interval_requests": 1,
            "retries": 3,
            "socket_timeout": cfg.timeout_s,
            "http_headers": {"User-Agent": cfg.session.user_agent},
            "logger": _Logger(),
        }
        if cfg.max_file_mb:
            options["max_filesize"] = self.ctx.max_bytes
        return options

    def resolve(self, ref: AttachmentRef, workdir: Path) -> Outcome:
        if self._yt_dlp is None:
            return Outcome(Status.RETRYABLE, detail="yt-dlp is not installed")
        client = self.ctx.session_client
        if client is None:
            raise RuntimeError("VideoResolver used without a session")
        client.wait_turn("vkvideo.ru")
        try:
            with self._yt_dlp.YoutubeDL(self._options(workdir)) as ydl:
                for cookie in self.ctx.cookies:
                    ydl.cookiejar.set_cookie(cookie)
                # First look only at what VK says, so an embed never causes requests elsewhere.
                info = ydl.extract_info(ref.url, download=False, process=False)
                if external := external_ref(ydl, info or {}):
                    return Outcome(Status.EXTERNAL, detail=external)
                ydl.process_ie_result(info, download=True)
        except self._yt_dlp.utils.YoutubeDLError as exc:
            outcome = classify_error(str(exc))
        else:
            outcome = self._result(workdir)
        # yt-dlp makes its own requests, so tell the circuit breaker how they went.
        if outcome.status == Status.RETRYABLE:
            client.record("error")
        else:
            client.record("denied" if outcome.detail == _FORBIDDEN else "ok")
        return outcome

    def _result(self, workdir: Path) -> Outcome:
        files = [p for p in workdir.glob("video.*") if p.suffix not in (".part", ".ytdl")]
        if not files:
            if self.ctx.max_bytes:
                return Outcome(Status.EXCLUDED, detail="over fetch.max_file_mb")
            return Outcome(Status.RETRYABLE, detail="yt-dlp produced no file")
        path = max(files, key=lambda p: p.stat().st_size)
        if path.stat().st_size == 0 or not is_playable(path):
            return Outcome(Status.NOT_A_FILE, detail="not a readable video")
        ext = clean_ext(path.name, "mp4")
        return Outcome.downloaded(path, ext, {"mkv": "video/x-matroska"}.get(ext, f"video/{ext}"))
