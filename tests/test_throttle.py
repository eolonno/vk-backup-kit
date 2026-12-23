from __future__ import annotations

import random
import socketserver
import threading

import pytest

from vkbackup.errors import SafetyStop
from vkbackup.throttle import (
    Policy,
    PoliteClient,
    is_login_url,
    looks_like_challenge,
    parse_retry_after,
)

URL = "https://cdn.example/x"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def client(clock: Clock, **policy) -> PoliteClient:
    values = {"jitter_s": 0.0, **policy}
    return PoliteClient(Policy(**values), sleep=clock.sleep, clock=clock, rng=random.Random(1))


def test_pacing_per_host_and_global(web):
    clock = Clock()
    c = client(clock)
    for host in ("a", "a", "b"):
        web.add(f"https://{host}.example/", b"ok")
        c.get(f"https://{host}.example/")
    assert clock.sleeps == [3.0, 1.0]


def test_jitter_stays_in_range(web):
    clock = Clock()
    c = client(clock, jitter_s=2.0, per_host_interval_s=0.0)
    web.add(URL, b"ok")
    for _ in range(20):
        c.get(URL)
    assert all(1.0 <= s <= 3.0 for s in clock.sleeps) and len(set(clock.sleeps)) > 10


def test_backoff_doubles_then_succeeds(web):
    clock = Clock()
    c = client(clock, interval_s=0.0, per_host_interval_s=0.0)
    web.add(URL, status=500)
    web.fail(URL)
    web.add(URL, b"done")
    got = c.get(URL)
    assert (got.status, got.attempts, got.body) == (200, 3, b"done")
    first, second = clock.sleeps
    assert 10 <= first <= 12 and 20 <= second <= 24
    assert c.metrics.retries == 2 and c.metrics.transport_errors == 1


def test_retry_after_is_respected(web):
    clock = Clock()
    c = client(clock)
    web.add(URL, status=429, Retry_After="120")
    web.add(URL, b"ok")
    assert c.get(URL).status == 200
    assert max(clock.sleeps) >= 120


def test_long_retry_after_stops_the_run(web):
    web.add(URL, status=503, Retry_After="7200")
    with pytest.raises(SafetyStop, match="7200s"):
        client(Clock()).get(URL)
    assert len(web.calls) == 1


def test_consecutive_throttling_opens_the_breaker(web):
    web.add(URL, status=429)
    c = client(Clock())
    with pytest.raises(SafetyStop, match="3 throttling responses in a row"):
        c.get(URL)
    assert len(web.calls) == 3 and c.metrics.stopped


def test_scattered_throttling_opens_the_breaker():
    c = client(Clock())
    with pytest.raises(SafetyStop, match="repeated throttling"):
        for _ in range(5):
            c.record("throttle")
            c.record("ok")


@pytest.mark.parametrize("signal", ["error", "denied"])
def test_breaker_counts_only_streaks(signal):
    c = client(Clock(), breaker_errors=3, breaker_denied=3)
    for _ in range(5):
        c.record(signal)
        c.record(signal)
        c.record("ok")
    with pytest.raises(SafetyStop, match="in a row"):
        for _ in range(3):
            c.record(signal)


def test_not_found_is_not_retried(web):
    web.add(URL, status=404)
    assert client(Clock()).get(URL).status == 404
    assert len(web.calls) == 1


def test_captcha_stops_at_once(web, tmp_path):
    web.add(URL, "<html>Captcha required</html>", Content_Type="text/html")
    with pytest.raises(SafetyStop, match="captcha"):
        client(Clock()).download(URL, tmp_path / "f")


def test_pages_may_mention_captcha_in_scripts():
    page = b"<html><script>initCaptcha()</script></html>"
    assert not looks_like_challenge(page, "text/html", page=True)
    assert looks_like_challenge(page, "text/html")
    assert looks_like_challenge(b"<html><img src=/captcha.php?captcha_sid=1>", "", page=True)
    assert not looks_like_challenge(b"\xff\xd8captcha", "image/jpeg")


def test_login_redirect_stops(web):
    web.add(URL, status=302, Location="https://login.vk.ru/?act=login")
    web.add("https://login.vk.ru/?act=login", "<html>login</html>")
    with pytest.raises(SafetyStop, match="login page"):
        client(Clock()).get(URL)


def test_download_limits_size(web, tmp_path):
    c = client(Clock())
    web.add(URL, b"x" * 100_000)
    assert c.download(URL, tmp_path / "f", max_bytes=1000).too_large
    web.add("https://cdn.example/y", b"x" * 10, Content_Length="5000")
    assert c.download("https://cdn.example/y", tmp_path / "f", max_bytes=1000).too_large
    got = c.download(URL, tmp_path / "f")
    assert got.size == 100_000 and (tmp_path / "f").stat().st_size == 100_000


def test_truncated_downloads_are_not_accepted(tmp_path):
    """Real HTTP: a connection that ends early must count as an error, not as a file."""
    replies = [b"Content-Length: 100\r\n\r\nshort", b"Content-Length: 4\r\n\r\nfull"]

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            while self.rfile.readline().strip():
                pass
            self.wfile.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n" + replies.pop(0))

    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        c = client(Clock())
        c.session.trust_env = False
        got = c.download(f"http://127.0.0.1:{server.server_address[1]}/x", tmp_path / "f")
        server.shutdown()
    assert (got.status, got.attempts, got.size) == (200, 2, 4)
    assert (tmp_path / "f").read_bytes() == b"full"


def test_helpers():
    assert parse_retry_after("5") == 5.0
    assert parse_retry_after("Thu, 01 Jan 1970 00:01:00 GMT", now=0) == 60.0
    assert parse_retry_after("later") is None and parse_retry_after(None) is None
    assert is_login_url("https://login.vk.com/?x") and is_login_url("https://vk.ru/login")
    assert not is_login_url("https://vk.com/doc1_2")
