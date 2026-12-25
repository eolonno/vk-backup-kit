"""When a planned job is due. All times are made up, so no test depends on the clock."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime

import pytest

from tests.test_control import Control, control  # noqa: F401 - a fixture
from tests.test_worker import Box
from vkbackup import worker as worker_module
from vkbackup.config import load_config, parse_timezone
from vkbackup.errors import RefusedError
from vkbackup.locking import state_lock
from vkbackup.publish import IMPORT_RUNNING
from vkbackup.schedule import Rule, last_due, next_due, parse_schedule

UTC3 = parse_timezone("UTC+03:00")
BERLIN = parse_timezone("Europe/Berlin")


def at(text: str, tz=UTC3) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=tz).timestamp()


@pytest.mark.parametrize(
    ("rule", "now", "last", "following"),
    [
        (Rule("day", 0, "03:00"), "2026-03-04T10:00", "2026-03-04T03:00", "2026-03-05T03:00"),
        (Rule("day", 0, "03:00"), "2026-03-04T02:59", "2026-03-03T03:00", "2026-03-04T03:00"),
        (Rule("day", 0, "03:00"), "2026-03-04T03:00", "2026-03-04T03:00", "2026-03-05T03:00"),
        # 4 March 2026 is a Wednesday; 1 is Monday and 7 is Sunday.
        (Rule("week", 3, "03:00"), "2026-03-04T10:00", "2026-03-04T03:00", "2026-03-11T03:00"),
        (Rule("week", 7, "03:00"), "2026-03-04T10:00", "2026-03-01T03:00", "2026-03-08T03:00"),
        (Rule("month", 1, "03:00"), "2026-03-04T10:00", "2026-03-01T03:00", "2026-04-01T03:00"),
        (Rule("month", 28, "23:59"), "2026-01-01T00:00", "2025-12-28T23:59", "2026-01-28T23:59"),
    ],
)
def test_the_last_and_the_next_time(rule, now, last, following):
    assert last_due(rule, at(now), UTC3) == at(last)
    assert next_due(rule, at(now), UTC3) == at(following)


def test_the_time_follows_the_change_of_the_clocks():
    rule = Rule("day", 0, "05:00")  # summer time begins on 29 March 2026
    before, after = at("2026-03-28T12:00", BERLIN), at("2026-03-29T12:00", BERLIN)
    assert next_due(rule, before, BERLIN) == at("2026-03-29T05:00", BERLIN)
    assert last_due(rule, after, BERLIN) - last_due(rule, before, BERLIN) == 23 * 3600


@pytest.mark.parametrize("day", ["2026-03-29", "2026-10-25"])  # 02:30 is missing, or there twice
def test_a_strange_night_has_one_run(day):
    rule = Rule("day", 0, "02:30")
    begin = at(f"{day}T00:00", BERLIN)
    seen = {last_due(rule, begin + minute * 60, BERLIN) for minute in range(60, 12 * 60)}
    assert len({due for due in seen if due > begin}) == 1


def test_a_time_that_is_skipped_at_midnight_comes_a_little_later():
    nuuk = parse_timezone("America/Nuuk")  # 28 March 2026 ends at 23:00
    now = at("2026-03-29T00:10", nuuk)
    assert next_due(Rule("day", 0, "23:30"), now, nuuk) == at("2026-03-29T00:30", nuuk)


def test_another_time_zone_moves_the_time():
    rule = Rule("day", 0, "03:00")
    now = at("2026-03-04T10:00")
    assert last_due(rule, now, UTC3) - last_due(rule, now, parse_timezone("UTC+05:00")) == 7200


def test_a_schedule_is_checked():
    rule = {"every": "week", "on": 1, "time": "03:00"}
    assert parse_schedule({}) == {}
    assert parse_schedule({"retry": rule}) == {"retry": Rule("week", 1, "03:00")}
    daily = {"every": "day", "time": "23:59"}
    assert parse_schedule({"verify": daily}) == {"verify": Rule("day", 0, "23:59")}


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {"fetch": {"every": "day", "time": "03:00"}},
        {"import": {"every": "day", "time": "03:00"}},
        {"retry": None},
        {"retry": {}},
        {"retry": {"every": "hour", "time": "03:00"}},
        {"retry": {"every": ["day"], "time": "03:00"}},
        {"retry": {"every": "day", "time": "3:00"}},
        {"retry": {"every": "day", "time": "24:00"}},
        {"retry": {"every": "day", "time": "03:60"}},
        {"retry": {"every": "day", "time": "03:00\n"}},
        {"retry": {"every": "day", "time": "\u0660\u0663:00"}},
        {"retry": {"every": "day", "time": 300}},
        {"retry": {"every": "day", "on": 1, "time": "03:00"}},
        {"retry": {"every": "week", "time": "03:00"}},
        {"retry": {"every": "week", "on": 0, "time": "03:00"}},
        {"retry": {"every": "week", "on": 8, "time": "03:00"}},
        {"retry": {"every": "week", "on": True, "time": "03:00"}},
        {"retry": {"every": "month", "on": 29, "time": "03:00"}},
        {"retry": {"every": "day", "time": "03:00", "session": True}},
    ],
)
def test_anything_else_is_refused(data):
    with pytest.raises(ValueError):
        parse_schedule(data)


# -- the worker -----------------------------------------------------------------------------

NIGHTLY = {"every": "day", "time": "03:00"}
NOON = at("2026-03-04T12:00")
HOUR = 3600.0


class Planned:
    """A worker with an imported archive, whose commands are only written down."""

    def __init__(self, box: Box, monkeypatch: pytest.MonkeyPatch) -> None:
        self.box, self.time = box, NOON
        config = box.root / "vkbackup.toml"
        config.write_text(config.read_text().replace("[worker]\n", '[worker]\nsocket = "s"\n'))
        box.drop()
        self.restart()
        box.tick()
        box.tick(31)
        self.ran: list[str] = []

        def run(_worker, *args, **_more):
            self.ran.append(" ".join(args))
            return 0

        monkeypatch.setattr(worker_module.Worker, "_run", run)

    def restart(self) -> None:
        self.box.worker = self.box.new_worker()
        self.box.worker.wall = lambda: self.time

    def tick(self, hours: float = 0) -> list[str]:
        self.time += hours * HOUR
        self.box.tick()
        return self.ran


@pytest.fixture
def planned(project, monkeypatch) -> Planned:
    return Planned(Box(project, monkeypatch), monkeypatch)


def test_nothing_starts_without_a_schedule(planned):
    planned.tick()
    assert planned.tick(24 * 40) == []


def test_a_job_starts_at_its_time_and_only_once(planned):
    planned.box.worker.set_schedule({"retry": NIGHTLY})
    assert planned.tick() == []  # 03:00 of today was before the schedule
    assert planned.tick(14.9) == []
    assert planned.tick(0.2) == ["fetch --retry-failed"]
    assert len(planned.tick()) == len(planned.tick(23)) == 1
    assert len(planned.tick(1)) == 2


def test_missed_times_run_once_after_a_start(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.time += 24 * 10 * HOUR
    planned.restart()
    planned.tick()  # the first look checks the catalog
    assert planned.tick() == ["verify"]
    planned.restart()
    planned.tick()
    assert planned.tick() == ["verify"]


def test_two_jobs_at_the_same_time_run_one_after_the_other(planned):
    planned.box.worker.set_schedule({"retry": NIGHTLY, "verify": NIGHTLY})
    assert len(planned.tick(24)) == 1
    assert sorted(planned.tick()) == ["fetch --retry-failed", "verify"]
    assert len(planned.tick()) == 2


def test_a_planned_job_waits_for_another_command(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    with state_lock(planned.box.root / "state"):
        assert planned.tick(24) == []
    planned.tick()  # the command may have changed the catalog, so this look checks it
    assert planned.tick() == ["verify"]


def test_a_planned_job_waits_for_a_job_of_the_user(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.box.worker.submit("metadata", [], [])
    assert planned.tick(24) == ["metadata"]
    assert planned.tick() == ["metadata", "verify"]


def test_a_time_is_used_up_before_the_job_starts(planned, monkeypatch):
    """Or a job that ends the worker would begin again after every restart."""

    def crash(*_args, **_more):
        raise KeyboardInterrupt

    planned.box.worker.set_schedule({"verify": NIGHTLY})
    with monkeypatch.context() as patch:
        patch.setattr(worker_module.Worker, "_run", crash)
        with pytest.raises(KeyboardInterrupt):
            planned.tick(24)
    planned.restart()
    planned.tick()
    assert planned.tick() == []


def test_only_a_changed_rule_begins_anew(planned):
    worker = planned.box.worker
    worker.set_schedule({"retry": NIGHTLY, "verify": NIGHTLY})
    planned.time += 24 * HOUR
    worker.set_schedule({"retry": NIGHTLY, "verify": {"every": "day", "time": "04:00"}})
    planned.tick()
    assert planned.tick() == ["fetch --retry-failed"]


def test_a_half_import_is_noticed_before_a_missed_job(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.time += 24 * HOUR
    with closing(sqlite3.connect(planned.box.root / "state" / "catalog.sqlite")) as catalog:
        catalog.execute("INSERT INTO meta (key, value) VALUES (?, '1')", (IMPORT_RUNNING,))
        catalog.commit()
    planned.restart()
    planned.tick()
    planned.tick()
    assert "verify" not in planned.ran
    with closing(sqlite3.connect(planned.box.root / "state" / "catalog.sqlite")) as catalog:
        catalog.execute("DELETE FROM meta WHERE key = ?", (IMPORT_RUNNING,))
        catalog.commit()
    planned.restart()
    planned.tick()
    assert "verify" in planned.tick()  # its time was not used up meanwhile


def test_a_schedule_can_be_removed(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.box.worker.set_schedule({})
    assert planned.tick(48) == []


def test_a_clock_that_was_wrong_does_not_block_the_schedule(planned):
    planned.time += 24 * 365 * HOUR
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.time = NOON
    assert planned.tick() == []
    assert planned.tick(24) == ["verify"]


def test_a_clock_that_is_set_back_a_little_repeats_nothing(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    assert planned.tick(15.05) == ["verify"]
    planned.tick(-0.1)
    assert planned.tick(0.2) == ["verify"]


def test_a_full_disk_delays_a_planned_job(planned, monkeypatch):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    tries = []

    def fail(path, *_args, **_more):
        if path.name == "worker.json":
            tries.append(path)
            raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(worker_module, "write_json_atomic", fail)
        assert planned.tick(24) == planned.tick() == []
    assert len(tries) == 1
    planned.box.now += 31
    assert planned.tick() == ["verify"]


def test_a_new_schedule_ends_a_long_pause(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    begun = time.monotonic()
    planned.box.worker._rest(20)
    assert time.monotonic() - begun < 10


def test_without_the_socket_nothing_is_planned(planned):
    """The page that turns the schedule off could not be used either."""
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    config = planned.box.root / "vkbackup.toml"
    config.write_text(config.read_text().replace('socket = "s"\n', ""))
    planned.restart()
    planned.tick()
    assert planned.tick(24) == []


@pytest.mark.parametrize("saved", [{"retry": {"every": "hour"}}, [], "x"])
def test_a_damaged_schedule_is_ignored(planned, saved):
    planned.box.worker._remember(schedule=saved, planned=saved)
    planned.restart()
    assert planned.tick(48) == []
    assert planned.box.worker.schedule()["schedule"] == {}


def test_the_time_zone_is_the_one_of_the_site(planned):
    config = planned.box.root / "vkbackup.toml"
    config.write_text(config.read_text() + '\n[viewer]\ntimezone = "UTC+01:00"\n')
    planned.tick()
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    assert planned.tick(16) == []  # 04:00 at UTC+3
    assert planned.tick(1.1) == ["verify"]


def test_a_schedule_that_cannot_be_saved_is_refused(planned, monkeypatch):
    worker = planned.box.worker
    worker.set_schedule({"verify": NIGHTLY})

    def fail(*_args, **_more):
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(worker_module, "write_json_atomic", fail)
        with pytest.raises(RefusedError, match="not_saved"):
            worker.set_schedule({})
    assert worker.schedule()["schedule"] == {"verify": {**NIGHTLY, "on": 0}}


def test_a_long_pause_between_looks_does_not_delay_a_job(planned):
    config = planned.box.root / "vkbackup.toml"
    config.write_text(config.read_text().replace("poll_s = 1\n", "poll_s = 86400\n"))
    planned.tick()
    assert planned.box.worker._pause_between_looks() == 86400
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    assert planned.box.worker._pause_between_looks() == 60


def test_the_schedule_over_the_socket(control: Control):  # noqa: F811
    weekly = {"every": "week", "on": 1, "time": "03:00"}
    with control:
        assert control.call("GET", "/schedule") == (
            200,
            {"schedule": {}, "next": {}, "timezone": "UTC+03:00"},
        )
        assert control.call("POST", "/schedule", {"retry": weekly}) == (202, {"ok": True})
        status, answer = control.call("GET", "/schedule")
        assert status == 200 and answer["schedule"] == {"retry": weekly}
        due = datetime.fromisoformat(answer["next"]["retry"])
        assert due.isoweekday() == 1 and f"{due:%H:%M}" == "03:00"
        for body in ({"fetch": weekly}, {"retry": {}}, [], b"{"):
            assert control.call("POST", "/schedule", body) == (400, {"error": "bad_request"})
        plain = {"Content-Type": "text/plain"}
        assert control.call("POST", "/schedule", {}, **plain) == (415, {"error": "not_json"})
        assert control.call("GET", "/schedule")[1]["schedule"] == {"retry": weekly}
    config = control.worker.config_path
    again = worker_module.Worker(load_config(config, env={}), config)
    assert again.schedule()["schedule"] == {"retry": weekly}
    assert json.loads(control.worker._memory_path.read_text())["schedule"] == {"retry": weekly}


def test_a_clock_that_is_far_behind_at_boot_repeats_nothing(planned):
    """Small computers without a battery begin in 1970 until they reach a time server."""
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    assert planned.tick(24) == ["verify"]
    now = planned.time
    for _ in range(3):
        planned.time = 100.0
        planned.restart()
        planned.tick()
        planned.tick()
        planned.time = now + 60
        planned.tick()
        assert planned.tick() == ["verify"]
    assert planned.tick(24) == ["verify", "verify"]


def test_a_half_import_by_hand_is_noticed_before_a_planned_job(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    with state_lock(planned.box.root / "state"):
        planned.tick(24)
        with closing(sqlite3.connect(planned.box.root / "state" / "catalog.sqlite")) as catalog:
            catalog.execute("INSERT INTO meta (key, value) VALUES (?, '1')", (IMPORT_RUNNING,))
            catalog.commit()
    planned.tick()
    planned.tick()
    assert "verify" not in planned.ran


def test_an_unreadable_catalog_starts_nothing(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    (planned.box.root / "state" / "catalog.sqlite").write_bytes(b"not a database" * 100)
    planned.restart()
    planned.tick(24)
    planned.tick()
    assert "verify" not in planned.ran


def test_the_job_that_was_missed_first_goes_first(planned):
    early = {"every": "day", "time": "02:00"}
    planned.box.worker.set_schedule({"retry": NIGHTLY, "verify": early})
    planned.tick(24)
    assert planned.tick() == ["verify", "fetch --retry-failed"]


def test_the_user_may_be_faster(planned, monkeypatch):
    def busy(*_args):
        raise RefusedError("busy")

    planned.box.worker.set_schedule({"verify": NIGHTLY})
    monkeypatch.setattr(planned.box.worker, "submit", busy)
    assert planned.tick(24) == []


def test_nothing_is_written_while_nothing_is_due(planned, monkeypatch):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.tick()
    real, written = worker_module.write_json_atomic, []

    def write(path, data, **more):
        written.append(path.name)
        real(path, data, **more)

    monkeypatch.setattr(worker_module, "write_json_atomic", write)
    for _ in range(3):
        planned.tick(1)
    assert "worker.json" not in written


def test_a_full_disk_is_forgotten_when_there_is_space_again(planned, monkeypatch):
    planned.box.worker.set_schedule({"verify": NIGHTLY})

    def fail(path, *_args, **_more):
        if path.name == "worker.json":
            raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(worker_module, "write_json_atomic", fail)
        planned.tick(24)
    assert "schedule" in planned.box.worker._pauses
    planned.box.now += 31
    assert planned.tick() == ["verify"]
    assert "schedule" not in planned.box.worker._pauses


def test_a_corrected_clock_that_was_far_ahead_runs_a_job_only_once(planned):
    planned.time += 24 * 365 * HOUR
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.time = NOON
    planned.tick()
    assert planned.tick(24) == ["verify"]
    for _ in range(3):
        planned.tick()
    assert planned.ran == ["verify"]


def test_a_clock_that_is_far_behind_twice_repeats_nothing(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    now = planned.time
    for wrong in (100.0, 100.0 + 48 * HOUR):
        planned.time = wrong
        planned.tick()
        planned.time = now
        planned.tick()
    assert planned.tick() == []


def test_a_corrected_clock_does_not_stop_a_computer_that_is_off_at_night(planned):
    planned.time += 24 * 365 * HOUR
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.time = NOON
    planned.tick()
    for day in range(1, 4):
        planned.time = NOON + 24 * day * HOUR  # it was off at 03:00
        planned.restart()
        planned.tick()
        assert planned.tick() == ["verify"] * day


def test_a_replaced_time_is_written_only_once(planned, monkeypatch):
    planned.time += 24 * 365 * HOUR
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.time = NOON
    planned.tick()
    planned.tick()
    real, written = worker_module.write_json_atomic, []

    def write(path, data, **more):
        written.append(path.name)
        real(path, data, **more)

    monkeypatch.setattr(worker_module, "write_json_atomic", write)
    for _ in range(3):
        planned.tick(1)
    assert "worker.json" not in written


def test_a_replaced_time_that_is_far_ahead_itself_is_replaced(planned):
    worker = planned.box.worker
    worker.set_schedule({"verify": NIGHTLY})
    year = 24 * 365 * HOUR
    worker._memory.update(
        planned={"verify": int(NOON + 2 * year)}, lowered={"verify": int(NOON + year)}
    )
    assert planned.tick() == []
    assert planned.tick(24) == ["verify"]


def test_a_changed_rule_forgets_the_replaced_time(planned):
    worker, year = planned.box.worker, 24 * 365 * HOUR
    planned.time = NOON + year
    worker.set_schedule({"verify": NIGHTLY})
    planned.time = NOON
    planned.tick()  # replaces the time
    planned.time = NOON + year + 48 * HOUR  # wrong again, and the rule is changed now
    worker.set_schedule({"verify": {"every": "day", "time": "04:00"}})
    planned.time = NOON + 48 * HOUR
    planned.tick()
    assert planned.tick() == []
    assert planned.tick(24) == ["verify"]


@pytest.mark.parametrize("damaged", [None, [], 5, {"verify": "x"}, {"verify": True}])
def test_a_damaged_replaced_time_is_ignored(planned, damaged):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.box.worker._memory["lowered"] = damaged
    assert planned.tick() == []
    assert planned.tick(24) == ["verify"]


def test_the_same_rule_sent_again_keeps_the_replaced_time(planned):
    planned.time += 24 * 365 * HOUR
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.time = NOON
    planned.tick()
    planned.time = NOON + 24 * HOUR  # 03:00 has passed, and no look since
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.tick()
    assert planned.tick() == ["verify"]
