from __future__ import annotations

from datetime import date

import pytest

from tests import fake_export as fx
from vkbackup.catalog import Catalog
from vkbackup.config import ScopeConfig
from vkbackup.errors import ExportError, VkBackupError
from vkbackup.indexer import index_export
from vkbackup.models import Status

ALL = ScopeConfig()


@pytest.fixture
def indexed(catalog, make_config) -> Catalog:
    index_export(make_config(), catalog)
    return catalog


def test_index_is_idempotent(indexed, make_config):
    expected = {"conversations": 4, "messages": 6, "attachments": 10}
    assert indexed.totals() == expected
    assert index_export(make_config(), indexed) == expected
    assert (fx.TEAM, "Team: A/B", "group") in indexed.conversations()


def test_a_newer_export_refreshes_links_and_keeps_results(indexed, make_config, tmp_path):
    first = indexed.queue(ALL, kinds=["photo"])[0]
    indexed.record(first.att_id, Status.VERIFIED, "r", sha256="x")
    message = fx.Msg(
        1, "8:21:08 pm on 17 Aug 2018", attachments=[("Photo", "https://a.userapi.com/new.jpg")]
    )
    fx.build(tmp_path / "Archive.zip", {fx.ALICE: ("Alice Renamed", [message])})
    index_export(make_config(), indexed)
    row = indexed.db.execute("SELECT url FROM attachments WHERE msg_id = '1'").fetchone()
    assert row[0].endswith("new.jpg") and indexed.totals()["messages"] == 6
    counts = {status: n for *_, status, n in indexed.status_counts(ScopeConfig(chat_kinds=("dm",)))}
    assert counts[Status.VERIFIED] == 1


def test_another_account_is_refused(indexed, make_config):
    indexed.set_meta("owner_id", "5")
    with pytest.raises(ExportError, match="different VK account"):
        index_export(make_config(), indexed)


@pytest.mark.parametrize(
    ("scope", "count"),
    [
        ({}, 10),
        ({"chat_kinds": ("group",)}, 2),
        ({"include_chats": ("alice*",)}, 8),
        ({"include_chats": (fx.TEAM,)}, 2),
        ({"exclude_chats": ("Alice*", fx.TEAM)}, 0),
        ({"attachment_types": ("photo",)}, 4),
        ({"own_uploads_only": True}, 2),
        ({"date_from": date(2019, 1, 1), "date_to": date(2019, 12, 31)}, 7),
    ],
)
def test_scope(indexed, scope, count):
    assert len(indexed.queue(ScopeConfig(**scope))) == count


def test_queue_order(indexed):
    """No-link items, then own uploads, then others; known-bad items last."""
    queue = indexed.queue(ALL)
    assert [q.url_kind for q in queue[:2]] == ["none", "none"]
    assert [q.msg_id for q in queue[2:4]] == ["2", "2"]
    indexed.record(queue[2].att_id, Status.RETRYABLE, "r")
    indexed.record(queue[2].att_id, Status.RETRYABLE, "r")
    indexed.record(queue[3].att_id, Status.RETRYABLE, "r")
    assert [q.att_id for q in indexed.queue(ALL)[-2:]] == [queue[3].att_id, queue[2].att_id]


def test_queue_selection(indexed):
    ids = [q.att_id for q in indexed.queue(ALL)]
    for att_id, status in zip(
        ids,
        [Status.VERIFIED, Status.AUTH_REQUIRED, Status.NOT_A_FILE, Status.RETRYABLE],
        strict=False,
    ):
        indexed.record(att_id, status, "r")
    size = lambda **kw: len(indexed.queue(ALL, **kw))  # noqa: E731
    assert size() == 7
    assert size(session=True) == 8
    assert size(retry_failed=True) == 9


def test_newer_schema_is_refused(tmp_path):
    cat = Catalog(tmp_path / "c.sqlite")
    cat.db.execute("PRAGMA user_version = 99")
    cat.close()
    with pytest.raises(VkBackupError, match="newer version"):
        Catalog(tmp_path / "c.sqlite")
