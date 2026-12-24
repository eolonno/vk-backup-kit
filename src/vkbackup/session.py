"""The logged-in VK session, built from a cookies.txt file or a local browser profile.

VK ties a session to the public IP address of the login. Session fetching therefore has
to run from the same public IP as the browser the cookies come from.
"""

from __future__ import annotations

import http.cookiejar
import logging
from collections.abc import Iterable
from urllib.parse import urlsplit

import requests

from vkbackup.config import SessionConfig
from vkbackup.errors import SafetyStop, SessionError
from vkbackup.logs import register_secrets
from vkbackup.throttle import PoliteClient, is_login_url

log = logging.getLogger("vkbackup.session")

CHECK_URL = "https://vk.ru/feed"
_VK_DOMAINS = ("vk.com", "vk.ru", "vkvideo.ru", "userapi.com")


def is_configured(cfg: SessionConfig) -> bool:
    return bool(cfg.cookies_file or cfg.browser)


def _load(cfg: SessionConfig) -> Iterable[http.cookiejar.Cookie]:
    if cfg.cookies_file:
        jar = http.cookiejar.MozillaCookieJar(cfg.cookies_file)
        try:
            jar.load(ignore_discard=True, ignore_expires=True)
        except FileNotFoundError:
            raise SessionError(f"cookies file not found: {cfg.cookies_file}") from None
        except PermissionError:
            raise SessionError(f"no permission to read {cfg.cookies_file}") from None
        except (OSError, UnicodeDecodeError):  # LoadError is an OSError
            # The original message may quote a cookie line, so it is not passed on.
            raise SessionError(
                f"cannot read {cfg.cookies_file}: not a Netscape cookies.txt file"
            ) from None
        return jar
    if cfg.browser:
        try:
            from yt_dlp.cookies import extract_cookies_from_browser
        except ImportError:
            raise SessionError(
                "reading browser cookies needs yt-dlp: pip install 'vk-backup-kit[browser]'"
            ) from None
        try:
            return extract_cookies_from_browser(cfg.browser, cfg.profile or None)  # type: ignore[no-any-return]
        except Exception as exc:
            raise SessionError(
                f"cannot read cookies from {cfg.browser}: {type(exc).__name__}"
            ) from None
    raise SessionError(
        "no session configured; set fetch.session.cookies_file or fetch.session.browser"
    )


def load_cookies(cfg: SessionConfig) -> list[http.cookiejar.Cookie]:
    """VK cookies only. Their values are registered for redaction."""
    cookies = [
        c
        for c in _load(cfg)
        if any(c.domain.lstrip(".") == d or c.domain.endswith(f".{d}") for d in _VK_DOMAINS)
    ]
    register_secrets(c.value for c in cookies if c.value)
    if not cookies:
        raise SessionError("no VK cookies found; log in to vk.ru in that browser first")
    return cookies


def add_cookies(session: requests.Session, cookies: Iterable[http.cookiejar.Cookie]) -> None:
    for cookie in cookies:
        session.cookies.set_cookie(cookie)


def check_login(client: PoliteClient) -> None:
    """Raise SafetyStop unless VK treats the session as logged in."""
    client.wait_turn(urlsplit(CHECK_URL).hostname or "")
    client.metrics.requests += 1
    try:
        response = client.session.get(
            CHECK_URL, timeout=client.policy.timeout_s, allow_redirects=False
        )
    except requests.RequestException as exc:
        raise SessionError(f"cannot reach vk.ru: {type(exc).__name__}") from None
    location = response.headers.get("Location", "")
    if response.is_redirect and (is_login_url(location) or "login" in location):
        raise SafetyStop(
            "the VK session is not logged in. Log in again in the browser and make sure this "
            "machine uses the same public IP address"
        )
    if response.status_code != 200:
        raise SafetyStop(f"unexpected HTTP {response.status_code} from the VK login check")
    log.info("VK session check passed")
