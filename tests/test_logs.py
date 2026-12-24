from __future__ import annotations

import json
import logging

from vkbackup.config import LoggingConfig
from vkbackup.logs import log_event, redact, register_secrets, setup_logging


def test_redact_urls_cookies_and_tokens():
    text = redact(
        "GET https://user:pw@sun9-1.userapi.com/s/v1/ig2/AbCd.jpg?size=1&sign=abc123 failed; "
        "Cookie: remixsid=deadbeef; other=1\naccess_token=vk1.a.zzz sign=qqq, see https://vk.ru/"
    )
    for secret in ("AbCd", "abc123", "pw@", "deadbeef", "vk1.a.zzz", "qqq"):
        assert secret not in text
    assert "https://sun9-1.userapi.com/[redacted]" in text and "https://vk.ru" in text


def test_redact_registered_values():
    register_secrets(["super-secret-cookie", "1"])
    assert "abc" not in redact("x,secret_access_key=abc,access_key_id=abc:y failed")
    assert redact("value super-secret-cookie 1") == "value [redacted] 1"


def test_plain_text_is_untouched():
    for text in ("VK API error 200: access to album denied", "120/300 (40%), ETA 5m02s"):
        assert redact(text) == text


def test_every_sink_is_redacted(tmp_path, capsys):
    path = tmp_path / "log.jsonl"
    setup_logging(LoggingConfig(console="json", json_file=path), "run-1", verbose=True)
    log = logging.getLogger("vkbackup.plugin.example")
    url = "https://vk.com/doc1_2?hash=TOPSECRET"
    log.info("fetching %s", url)
    log_event(log, "item", "x", url=url, nested={"list": [url]}, count=3)
    try:
        raise ValueError(f"cannot open {url}")
    except ValueError:
        log.exception("failed")
    written = path.read_text()
    assert "TOPSECRET" not in written + capsys.readouterr().err
    entries = [json.loads(line) for line in written.splitlines()]
    assert {e["run_id"] for e in entries} == {"run-1"}
    assert entries[1]["event"] == "item" and entries[1]["fields"]["count"] == 3
    assert "ValueError" in entries[2]["exception"]


def test_level_applies_to_the_console_only(tmp_path, capsys):
    path = tmp_path / "log.jsonl"
    setup_logging(LoggingConfig(level="WARNING", console="plain", json_file=path), "r")
    log = logging.getLogger("vkbackup.x")
    log.debug("detail")
    log.warning("careful")
    assert "detail" in path.read_text()
    err = capsys.readouterr().err
    assert "careful" in err and "detail" not in err
