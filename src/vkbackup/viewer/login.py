"""The login of the viewer, with a limit on guessing. The web app has the same rules."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal


def client_key(address: str) -> str:
    """One client can use every address of its IPv6 network, so these count together."""
    try:
        ip = ipaddress.ip_address(address.partition("%")[0])
    except ValueError:
        return address
    if isinstance(ip, ipaddress.IPv4Address):
        return str(ip)
    return str(ip.ipv4_mapped or ipaddress.ip_network((ip, 64), strict=False))


@dataclass
class _Failures:
    until: float
    guesses: set[bytes] = field(default_factory=set)


class LoginGuard:
    """After ``limit`` different wrong logins, an address has to wait, also with the right one."""

    def __init__(
        self,
        login: str,
        *,
        limit: int = 10,
        block_s: float = 60,
        clients: int = 1000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._login = login.encode()
        self._limit, self._block_s, self._clients, self._clock = limit, block_s, clients, clock
        self._failures: dict[str, _Failures] = {}  # the oldest first
        self._lock = threading.Lock()

    def check(self, address: str, header: str | None) -> Literal["ok", "wrong"] | int:
        """A number is how many seconds to wait."""
        client = client_key(address)
        with self._lock:
            now = self._clock()
            failures = self._failures.get(client)
            if failures and now >= failures.until:
                del self._failures[client]
                failures = None
            if failures and len(failures.guesses) >= self._limit:
                return math.ceil(failures.until - now)
            if self._matches(header):
                return "ok"
            if header:  # browsers ask without one first
                failures = failures or _Failures(0)
                guess = hashlib.sha256(header.encode()).digest()
                if guess in failures.guesses:
                    return "wrong"  # a program with an old password, which is no guessing
                failures.guesses.add(guess)
                failures.until = now + self._block_s
                self._failures.pop(client, None)
                self._failures[client] = failures
                if len(self._failures) > self._clients:
                    del self._failures[next(iter(self._failures))]
            return "wrong"

    def _matches(self, header: str | None) -> bool:
        scheme, _, value = (header or "").partition(" ")
        try:
            given = base64.b64decode(value, validate=True)
        except ValueError:
            return False
        return scheme.lower() == "basic" and hmac.compare_digest(given, self._login)
