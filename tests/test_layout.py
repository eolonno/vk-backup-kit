from __future__ import annotations

import pytest

from vkbackup.errors import ConfigError
from vkbackup.layout import (
    ENRICHED_VARS,
    PERSONAL_FOLDER,
    Action,
    ChatLabels,
    EnrichedLayout,
    Template,
    path_key,
    plan_layout,
    resolve_collisions,
    sanitize,
)
from vkbackup.models import Occurrence

SHA, OTHER = "a" * 64, "b" * 64


def occ(peer=5, kind="group", title="Team", sha=SHA, **kw) -> Occurrence:
    values = {
        "att_id": 1, "sha256": sha, "peer_id": peer, "msg_id": "10", "ord": 0,
        "ts_text": None, "ts_iso": "2019-03-04T05:06:07+03:00", "sender_id": 1,
        "sender_name": "Ann/Bob", "chat_title": title, "chat_kind": kind,
    }  # fmt: skip
    return Occurrence(**{**values, **kw})


def layout(template: str, chats) -> EnrichedLayout:
    return EnrichedLayout(Template(template, ENRICHED_VARS), ChatLabels(chats), "enriched")


@pytest.mark.parametrize(
    ("text", "clean"),
    [
        ('a\\b/c:d*e?f"g<h>i|j\x01k', "a_b_c_d_e_f_g_h_i_j_k"),
        ("  .hidden. ", "hidden"),
        ("..", "untitled"),
        ("", "untitled"),
        ("con", "_con"),
        ("Привет 🎉", "Привет 🎉"),
        ("x" * 150, "x" * 100),
        ("x" * 99 + ". y", "x" * 99),
    ],
)
def test_sanitize(text, clean):
    assert sanitize(text) == clean


def test_default_layout_groups_private_chats():
    chats = [(1, "Me", "self"), (2, "Alice", "dm"), (5, "Team", "group"), (-7, "News", "community")]
    paths = layout("{chat_group}/{sha256}.{ext}", chats)
    assert paths.path(occ(2, "dm", "Alice"), "jpg") == f"enriched/{PERSONAL_FOLDER}/{SHA}.jpg"
    assert paths.path(occ(1, "self", "Me"), "jpg") == f"enriched/{PERSONAL_FOLDER}/{SHA}.jpg"
    assert paths.path(occ(5), "jpg") == f"enriched/Team/{SHA}.jpg"


def test_duplicate_titles_get_the_chat_id():
    chats = [(5, "Team", "group"), (6, "team", "group"), (7, PERSONAL_FOLDER, "group")]
    paths = layout("{chat_group}/{sha256}.{ext}", chats)
    assert paths.path(occ(5), "jpg").split("/")[1] == "Team (5)"
    assert paths.path(occ(6), "jpg").split("/")[1] == "team (6)"
    assert paths.path(occ(7), "jpg").split("/")[1] == f"{PERSONAL_FOLDER} (7)"


def test_all_variables():
    template = (
        "{chat_kind}/{chat_title}/{chat_id}/{year}/{month}/{date}/"
        "{sender_name}-{msg_id}-{ord}-{sha8}-{sha2}.{ext}"
    )
    assert layout(template, [(5, "Team", "group")]).path(occ(), "jpg") == (
        "enriched/group/Team/5/2019/03/2019-03-04/Ann_Bob-10-0-aaaaaaaa-aa.jpg"
    )
    undated = layout("{year}/{sha256}.{ext}", []).path(occ(ts_iso=None), "jpg")
    assert undated == f"enriched/unknown/{SHA}.jpg"


def test_long_unicode_names_fit_the_file_system():
    long = "Ж" * 300
    paths = layout(
        "{chat_title}/{chat_title} {sender_name}.{ext}", [(5, long, "group"), (6, long, "group")]
    )
    path = paths.path(occ(sender_name=long), "jpg")
    assert all(len(part.encode()) <= 255 for part in path.split("/"))
    assert path.split("/")[1].endswith(" (5)") and path.endswith(".jpg")


def test_dangerous_titles_cannot_escape():
    paths = layout("{chat_title}/{sha256}.{ext}", [(5, "../../etc", "group"), (6, "..", "group")])
    for peer in (5, 6):
        assert ".." not in paths.path(occ(peer), "jpg").split("/")


def test_template_errors():
    for bad in (
        "{sha256!r}.{ext}",
        "{sha256:>9}.{ext}",
        "{}.{ext}",
        "{sha256.{ext}",
        "/{ext}.{ext}",
    ):
        with pytest.raises(ConfigError):
            Template(bad, ENRICHED_VARS)


def test_one_copy_per_chat():
    paths = layout("{chat_group}/{msg_id}.{ext}", [(5, "A", "group"), (6, "B", "group")])
    occurrences = [occ(5, msg_id="1"), occ(5, msg_id="2"), occ(6, msg_id="3")]
    assert paths.candidates(occurrences, "jpg") == ["enriched/A/1.jpg", "enriched/B/3.jpg"]


def test_collisions_keep_the_current_occupant():
    wanted = {SHA: ["x/1.jpg"], OTHER: ["x/1.JPG"]}
    assert resolve_collisions(wanted, {}) == {SHA: ["x/1.jpg"], OTHER: [f"x/1_{OTHER}.JPG"]}
    placed = resolve_collisions(wanted, {"x/1.jpg": OTHER})
    assert placed == {SHA: [f"x/1_{SHA}.jpg"], OTHER: ["x/1.JPG"]}
    foreign = resolve_collisions({SHA: ["x/1.jpg"]}, {"x/1.jpg": ""})
    assert foreign == {SHA: [f"x/1_{SHA}.jpg"]}


def test_plan_copies_then_moves_and_is_idempotent():
    want = {SHA: ["A/s.jpg", "B/s.jpg"], OTHER: ["A/o.jpg"]}
    have = {SHA: ["s.jpg"]}
    plan = plan_layout(want, have, ["s.jpg"])
    assert plan.actions == [
        Action("copy", SHA, "s.jpg", "A/s.jpg"),
        Action("move", SHA, "s.jpg", "B/s.jpg"),
    ]
    assert plan.missing == [OTHER]
    done = plan_layout(want, {SHA: want[SHA], OTHER: want[OTHER]}, [])
    assert not done.actions and not done.missing


def test_plan_never_deletes_or_overwrites():
    plan = plan_layout({SHA: ["A/s.jpg"]}, {SHA: ["A/s.jpg", "old/s.jpg"]}, [])
    assert not plan.actions and plan.extra == ["old/s.jpg"]
    blocked = plan_layout({SHA: ["A/s.jpg"]}, {SHA: ["s.jpg"]}, ["a/S.jpg", "s.jpg"])
    assert not blocked.actions and blocked.conflicts == ["A/s.jpg"]
    assert path_key("A/s.jpg") == path_key("a/S.jpg")
