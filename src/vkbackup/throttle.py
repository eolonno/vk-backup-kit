"""Polite HTTP: pacing, backoff, Retry-After and a circuit breaker.

Single-threaded by design. Every request waits for a global gap (interval plus random
jitter) and for a per-host gap. Throttling signals back off exponentially; when they
repeat, :class:`~vkbackup.errors.SafetyStop` ends the run, which can be resumed later.
Challenges are never solved or bypassed.
"""

from __future__ import annotations

import email.utils
import logging
import random
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urlsplit

import requests

from vkbackup.config import FetchConfig
from vkbackup.errors import SafetyStop
from vkbackup.logs import log_event

log = logging.getLogger("vkbackup.throttle")

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_CHALLENGE_MARKERS = (b"captcha", b"/challenge", b"are you a robot", b"too many requests")
_CAPTCHA_MARKERS = (b"captcha_sid", b"captcha_img")
_WINDOW = 50
_THROTTLES_IN_WINDOW = 5
_CHUNK = 1 << 16


@dataclass(frozen=True, slots=True)
class Policy:
    interval_s: float = 1.0
    jitter_s: float = 1.0
    per_host_interval_s: float = 3.0
    max_attempts: int = 4
    base_backoff_s: float = 10.0
    max_backoff_s: float = 300.0
    max_retry_after_s: float = 900.0
    breaker_throttles: int = 3
    breaker_errors: int = 15
    breaker_denied: int = 15
    timeout_s: float = 30.0

    @classmethod
    def anonymous(cls, cfg: FetchConfig) -> Policy:
        return cls(**{name: getattr(cfg, name) for name in cls.__slots__})

    @classmethod
    def for_session(cls, cfg: FetchConfig) -> Policy:
        values = {name: getattr(cfg, name) for name in cls.__slots__}
        values.update(
            interval_s=cfg.session.interval_s,
            jitter_s=cfg.session.jitter_s,
        )
        return cls(**values)


@dataclass(slots=True)
class HttpMetrics:
    requests: int = 0
    retries: int = 0
    throttle_events: int = 0
    server_errors: int = 0
    transport_errors: int = 0
    denied: int = 0
    pace_sleep_s: float = 0.0
    backoff_sleep_s: float = 0.0
    stopped: str | None = None
    by_http_status: Counter[str] = field(default_factory=Counter)

    def as_dict(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "retries": self.retries,
            "throttle_events": self.throttle_events,
            "server_errors": self.server_errors,
            "transport_errors": self.transport_errors,
            "denied": self.denied,
            "pace_sleep_s": round(self.pace_sleep_s, 1),
            "backoff_sleep_s": round(self.backoff_sleep_s, 1),
            "stopped": self.stopped,
            "by_http_status": dict(self.by_http_status),
        }


@dataclass(slots=True)
class Fetched:
    """Result of a request after all retries."""

    status: int | None  # None: transport error
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)  # lower-case names
    body: bytes = b""  # the first bytes when the body went to a file
    path: Path | None = None
    size: int = 0
    attempts: int = 1
    error: str = ""
    too_large: bool = False

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "").split(";")[0].strip().lower()

    @property
    def is_html(self) -> bool:
        return looks_like_html(self.body, self.content_type)

    @property
    def text(self) -> str:
        charset = "utf-8"
        if "charset=" in (header := self.headers.get("content-type", "")):
            charset = header.split("charset=", 1)[1].split(";")[0].strip(" \"'")
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


def looks_like_html(head: bytes, content_type: str = "") -> bool:
    return "html" in content_type or head.lstrip()[:15].lower().startswith((b"<!doctype", b"<html"))


def looks_like_challenge(body: bytes, content_type: str, *, page: bool = False) -> bool:
    """A captcha or robot check. Normal VK pages mention captcha in scripts, so for
    pages only the actual captcha form counts."""
    if not looks_like_html(body, content_type):
        return False
    if page:
        return any(m in body.lower() for m in _CAPTCHA_MARKERS)
    return any(m in body[:4096].lower() for m in _CHALLENGE_MARKERS)


def is_login_url(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return host.startswith("login.vk") or (
        host.endswith(("vk.com", "vk.ru")) and parts.path.rstrip("/") == "/login"
    )


def parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    """Seconds to wait, from either form of the Retry-After header."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        moment = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, moment.timestamp() - (time.time() if now is None else now))


class PoliteClient:
    """GET requests under a :class:`Policy`."""

    def __init__(
        self,
        policy: Policy | None = None,
        *,
        session: requests.Session | None = None,
        user_agent: str = "",
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self.policy = policy or Policy()
        self.session = session or requests.Session()
        if user_agent:
            self.session.headers["User-Agent"] = user_agent
        self.metrics = HttpMetrics()
        self._sleep = sleep
        self._clock = clock
        self._rng = rng or random.Random()  # noqa: S311 - jitter, not cryptography
        self._next_global = float("-inf")
        self._host_ready: dict[str, float] = {}
        self._recent: deque[str] = deque(maxlen=_WINDOW)
        self._streaks: Counter[str] = Counter()

    # -- pacing -------------------------------------------------------------------------

    def wait_turn(self, host: str) -> None:
        """Block until a request to ``host`` is allowed, and reserve that slot."""
        now = self._clock()
        ready = max(self._next_global, self._host_ready.get(host, now))
        if ready > now:
            self._sleep(ready - now)
            self.metrics.pace_sleep_s += ready - now
            now = ready
        self._host_ready[host] = now + self.policy.per_host_interval_s
        self._next_global = (
            now + self.policy.interval_s + self._rng.uniform(0, self.policy.jitter_s)
        )

    def _backoff(self, attempt: int, retry_after: float | None, reason: str) -> None:
        policy = self.policy
        if retry_after is not None and retry_after > policy.max_retry_after_s:
            self.stop(f"server asked to wait {retry_after:.0f}s (Retry-After)")
        delay = min(policy.max_backoff_s, policy.base_backoff_s * 2 ** (attempt - 1))
        delay = max(delay, retry_after or 0.0)
        delay += self._rng.uniform(0, delay * 0.2)
        log_event(
            log,
            "backoff",
            f"{reason}; waiting {delay:.0f}s before attempt {attempt + 1}",
            logging.WARNING,
            attempt=attempt,
            sleep_s=round(delay, 1),
            reason=reason,
        )
        self._sleep(delay)
        self.metrics.backoff_sleep_s += delay

    # -- circuit breaker ----------------------------------------------------------------

    def stop(self, reason: str) -> NoReturn:
        """End the run for safety."""
        self.metrics.stopped = reason
        raise SafetyStop(reason)

    def record(self, signal: str) -> None:
        """Feed the breaker: 'ok', 'throttle', 'denied', 'error' or 'notfound'."""
        self._recent.append(signal)
        self._streaks = Counter({signal: self._streaks[signal] + 1})
        policy, streak = self.policy, self._streaks[signal]
        if signal == "throttle" and streak >= policy.breaker_throttles:
            self.stop(f"{streak} throttling responses in a row")
        if self._recent.count("throttle") >= max(_THROTTLES_IN_WINDOW, policy.breaker_throttles):
            self.stop(f"repeated throttling within the last {len(self._recent)} responses")
        if signal == "denied" and streak >= policy.breaker_denied:
            self.stop(f"{streak} HTTP 401/403 responses in a row (possible block)")
        if signal == "error" and streak >= policy.breaker_errors:
            self.stop(f"{streak} server or transport errors in a row")

    # -- requests -----------------------------------------------------------------------

    def get(self, url: str, *, max_bytes: int = 32 << 20) -> Fetched:
        """Fetch a page into memory."""
        return self._get(url, None, max_bytes)

    def download(self, url: str, dest: Path, *, max_bytes: int = 0) -> Fetched:
        """Stream a file to ``dest``. ``max_bytes`` of 0 means no limit."""
        return self._get(url, dest, max_bytes)

    def _get(self, url: str, dest: Path | None, max_bytes: int) -> Fetched:
        host = urlsplit(url).hostname or ""
        attempt = 0
        while True:
            attempt += 1
            self.wait_turn(host)
            self.metrics.requests += 1
            self.metrics.retries += attempt > 1
            try:
                got = self._once(url, dest, max_bytes)
            except requests.RequestException as exc:
                self.metrics.transport_errors += 1
                got = Fetched(None, url, error=type(exc).__name__)
            got.attempts = attempt
            retry_after = parse_retry_after(got.headers.get("retry-after"))
            self._judge(got, retry_after, page=dest is None)
            retry = got.status is None or got.status in RETRY_STATUSES
            if not retry or attempt >= self.policy.max_attempts:
                return got
            reason = got.error if got.status is None else f"HTTP {got.status}"
            self._backoff(attempt, retry_after, f"{reason} from {host}")

    def _judge(self, got: Fetched, retry_after: float | None, *, page: bool) -> None:
        status = got.status
        if status is None:
            self.record("error")
            return
        self.metrics.by_http_status[str(status)] += 1
        if is_login_url(got.url):
            self.stop("VK redirected to the login page (session expired or different public IP)")
        if status < 500 and looks_like_challenge(got.body, got.content_type, page=page):
            self.metrics.throttle_events += 1
            self.stop("VK returned a captcha or challenge page")
        if status == 429 or (status == 503 and retry_after is not None):
            self.metrics.throttle_events += 1
            self.record("throttle")
        elif status in (401, 403):
            self.metrics.denied += 1
            self.record("denied")
        elif status >= 500:
            self.metrics.server_errors += 1
            self.record("error")
        else:
            self.record("notfound" if status in (404, 410) else "ok")

    def _once(self, url: str, dest: Path | None, max_bytes: int) -> Fetched:
        with self.session.get(url, stream=True, timeout=self.policy.timeout_s) as response:
            got = Fetched(
                response.status_code,
                response.url or url,
                {k.lower(): v for k, v in response.headers.items()},
            )
            chunks = response.iter_content(_CHUNK)
            if response.status_code != 200 or dest is None:
                limit = max_bytes if response.status_code == 200 else _CHUNK
                body = bytearray()
                for chunk in chunks:
                    body += chunk
                    if limit and len(body) > limit:
                        got.too_large = response.status_code == 200
                        break
                got.body, got.size = bytes(body), len(body)
                return got
            declared = got.headers.get("content-length", "")
            if max_bytes and declared.isdigit() and int(declared) > max_bytes:
                got.too_large = True
                return got
            with dest.open("wb") as out:
                for chunk in chunks:
                    if len(got.body) < 4096:
                        got.body += chunk[:4096]
                    out.write(chunk)
                    got.size += len(chunk)
                    if max_bytes and got.size > max_bytes:
                        got.too_large = True
                        break
            got.path = dest
            return got
