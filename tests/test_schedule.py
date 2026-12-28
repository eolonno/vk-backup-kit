"""When a planned job is due. All times are made up, so no test depends on the clock."""

from __future__ import annotations

import errno
import json
import sqlite3
import time
import tomllib
from contextlib import closing
from datetime import datetime

import pytest

from tests.test_control import Control, control  # noqa: F401 - a fixture
from tests.test_worker import Box
from vkbackup import settings_file
from vkbackup import worker as worker_module
from vkbackup.config import load_config, parse_timezone
from vkbackup.errors import RefusedError
from vkbackup.locking import state_lock
from vkbackup.publish import IMPORT_RUNNING
from vkbackup.schedule import Rule, last_due, next_due, parse_schedule, rules_version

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


def in_file(planned) -> dict:
    return tomllib.loads((planned.box.root / "vkbackup.toml").read_text("utf-8")).get(
        "schedule", {}
    )


def edit(planned, text: str) -> None:
    config = planned.box.root / "vkbackup.toml"
    config.write_text(config.read_text("utf-8") + text, "utf-8")


def older(planned, rules: dict, /, **more) -> None:
    """As a version left it that kept the rules in the state folder."""
    path = planned.box.worker._memory_path
    data = json.loads(path.read_text("utf-8"))
    data.pop("schedule_in_file", None)
    path.write_text(json.dumps({**data, "schedule": rules, **more}), "utf-8")
    planned.restart()


def read_only(monkeypatch) -> None:
    def fail(*_args, **_more):
        raise PermissionError(errno.EACCES, "read-only")

    monkeypatch.setattr(settings_file, "write_atomic", fail)


def test_the_rules_are_in_the_settings_file(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    assert in_file(planned) == {"verify": NIGHTLY}
    planned.box.worker.set_schedule({})
    assert in_file(planned) == {}


def test_a_rule_written_by_hand_does_not_run_for_an_earlier_time(planned):
    edit(planned, '\n[schedule.verify]\nevery = "day"\ntime = "11:00"\n')  # it is noon
    assert planned.tick() == []
    assert planned.tick(22) == []
    assert planned.tick(1.1) == ["verify"]


def test_a_rule_changed_by_hand_begins_anew(planned):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    planned.tick()
    config = planned.box.root / "vkbackup.toml"
    config.write_text(config.read_text("utf-8").replace("03:00", "11:30"), "utf-8")
    assert planned.tick() == []
    assert planned.tick(24) == ["verify"]


def test_older_rules_move_into_the_file_and_keep_their_times(planned):
    before = (planned.box.root / "vkbackup.toml").read_text("utf-8")
    older(planned, {"verify": {**NIGHTLY, "on": 0}}, planned={"verify": int(NOON - 24 * HOUR)})
    planned.tick()  # the first look checks the catalog
    assert planned.tick() == ["verify"]  # the one at 03:00 was missed
    assert in_file(planned) == {"verify": NIGHTLY}
    assert (planned.box.root / "vkbackup.toml").read_text("utf-8").startswith(before.rstrip())
    planned.box.worker.set_schedule({})
    planned.restart()
    assert planned.tick(48) == ["verify"] and in_file(planned) == {}  # they do not come back


def test_the_file_wins_over_older_rules(planned):
    older(planned, {"retry": {**NIGHTLY, "on": 0}})
    edit(planned, '\n[schedule.verify]\nevery = "day"\ntime = "05:00"\n')
    planned.tick()
    assert planned.box.worker.schedule()["schedule"].keys() == {"verify"}


def test_with_a_read_only_file_the_rules_stay_in_the_state(planned, monkeypatch):
    read_only(monkeypatch)
    older(planned, {"verify": {**NIGHTLY, "on": 0}})
    planned.tick()
    assert planned.box.worker.schedule()["schedule"] == {"verify": {**NIGHTLY, "on": 0}}
    planned.box.worker.set_schedule({"retry": NIGHTLY})
    planned.restart()
    assert planned.box.worker.schedule()["schedule"].keys() == {"retry"}
    planned.tick()
    assert planned.tick(24) == ["fetch --retry-failed"]
    assert in_file(planned) == {}


def test_the_file_is_as_before_if_the_state_cannot_be_saved(planned, monkeypatch):
    worker = planned.box.worker
    before = (planned.box.root / "vkbackup.toml").read_bytes()

    def fail(*_args, **_more):
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(worker_module, "write_json_atomic", fail)
    with pytest.raises(RefusedError, match="not_saved"):
        worker.set_schedule({"verify": NIGHTLY})
    assert (planned.box.root / "vkbackup.toml").read_bytes() == before
    assert worker.schedule()["schedule"] == {}


def test_a_crash_between_the_two_files_loses_no_rule(planned, monkeypatch):
    older(planned, {"retry": {**NIGHTLY, "on": 0}})
    worker = planned.box.worker

    def crash(**_values):
        raise KeyboardInterrupt

    monkeypatch.setattr(worker, "_save_schedule", crash)
    with pytest.raises(KeyboardInterrupt):
        worker.set_schedule({"retry": NIGHTLY, "verify": NIGHTLY})
    planned.restart()
    planned.tick()
    assert planned.box.worker.schedule()["schedule"].keys() == {"retry", "verify"}


def test_an_edited_rule_waits_until_that_is_remembered(planned, monkeypatch):
    worker, config = planned.box.worker, planned.box.root / "vkbackup.toml"
    worker.set_schedule({"verify": NIGHTLY})
    planned.tick()
    planned.time += 2 * HOUR  # 14:00, and the new time has passed already
    config.write_text(config.read_text("utf-8").replace("03:00", "13:00"), "utf-8")
    worker.cfg = load_config(config, env={})

    def fail(*_args, **_more):
        raise OSError(errno.ENOSPC, "full")

    with monkeypatch.context() as patch:
        patch.setattr(worker_module, "write_json_atomic", fail)
        worker._note_rules()
    assert worker._take_planned() is None  # there is space again, but the change is not noted
    worker._note_rules()
    assert worker._take_planned() is None
    planned.time += 24 * HOUR
    assert worker._take_planned() == "verify"


def test_rules_in_a_read_only_file_cannot_be_changed(planned, monkeypatch):
    planned.box.worker.set_schedule({"verify": NIGHTLY})
    read_only(monkeypatch)
    with pytest.raises(RefusedError, match="read_only"):
        planned.box.worker.set_schedule({})
    assert planned.box.worker.schedule()["schedule"].keys() == {"verify"}


def test_an_old_page_does_not_replace_newer_rules(planned):
    worker = planned.box.worker
    version = worker.schedule()["version"]
    worker.set_schedule({"schedule": {"verify": NIGHTLY}, "version": version})
    with pytest.raises(RefusedError, match="changed"):
        worker.set_schedule({"schedule": {}, "version": version})
    edit(planned, "\n# another setting\n")  # is no reason to refuse
    worker.set_schedule({"schedule": {}, "version": worker.schedule()["version"]})
    # A change by hand counts at once, before the worker has looked at the file.
    version = worker.schedule()["version"]
    edit(planned, '\n[schedule.verify]\nevery = "day"\ntime = "05:00"\n')
    with pytest.raises(RefusedError, match="changed"):
        worker.set_schedule({"schedule": {}, "version": version})


BY_HAND = '\n[schedule.retry]\nevery = "day"\ntime = "03:00"\n'


def delete_by_hand(planned) -> None:
    config = planned.box.root / "vkbackup.toml"
    config.write_text(config.read_text("utf-8").replace(BY_HAND, ""), "utf-8")
    assert in_file(planned) == {}


def assert_nothing_comes_back(planned) -> None:
    planned.tick()
    planned.tick()
    assert planned.tick(48) == [] and planned.tick() == []
    planned.restart()
    planned.tick()
    assert planned.tick(48) == [] and in_file(planned) == {}


def test_a_rule_deleted_by_hand_after_a_refused_save_stays_away(planned):
    worker = planned.box.worker
    planned.tick()
    version = worker.schedule()["version"]
    edit(planned, BY_HAND)
    with pytest.raises(RefusedError, match="changed"):
        worker.set_schedule({"schedule": {}, "version": version})
    planned.tick()
    delete_by_hand(planned)
    assert_nothing_comes_back(planned)


def test_a_rule_deleted_by_hand_after_a_read_only_answer_stays_away(planned, monkeypatch):
    planned.tick()
    edit(planned, BY_HAND)
    with monkeypatch.context() as patch:
        read_only(patch)
        with pytest.raises(RefusedError, match="read_only"):
            planned.box.worker.set_schedule({})
        planned.tick()
    delete_by_hand(planned)
    assert_nothing_comes_back(planned)


def test_that_the_file_counts_is_saved_again_after_a_failure(planned, monkeypatch):
    worker = planned.box.worker
    planned.tick()
    edit(planned, BY_HAND)
    worker._reload()

    def fail(*_args, **_more):
        raise OSError(errno.ENOSPC, "full")

    with monkeypatch.context() as patch:
        patch.setattr(worker_module, "write_json_atomic", fail)
        worker._move_rules()
    planned.tick()
    delete_by_hand(planned)
    assert_nothing_comes_back(planned)


def test_the_same_rule_in_both_places_does_not_come_back_either(planned, monkeypatch):
    older(planned, {"retry": {**NIGHTLY, "on": 0}})
    edit(planned, BY_HAND)
    worker = planned.box.worker
    worker._reload()

    def fail(*_args, **_more):
        raise OSError(errno.ENOSPC, "full")

    with monkeypatch.context() as patch:
        patch.setattr(worker_module, "write_json_atomic", fail)
        worker._move_rules()
    planned.tick()
    delete_by_hand(planned)
    assert_nothing_comes_back(planned)


def test_a_failed_save_keeps_the_version_before(planned, monkeypatch):
    worker = planned.box.worker
    worker.set_schedule({"verify": NIGHTLY})
    previous = planned.box.root / "vkbackup.toml.previous"
    config = planned.box.root / "vkbackup.toml"
    good = config.read_bytes()

    def fail(*_args, **_more):
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(worker_module, "write_json_atomic", fail)
    with pytest.raises(RefusedError, match="not_saved"):
        worker.set_schedule({"retry": NIGHTLY})
    assert config.read_bytes() == good
    assert b"schedule.retry" not in previous.read_bytes()


def test_a_crash_while_rules_are_cleared_brings_none_back(planned, monkeypatch):
    older(planned, {"retry": {**NIGHTLY, "on": 0}})
    worker, save = planned.box.worker, planned.box.worker._save_schedule
    edit(planned, BY_HAND)

    def crash(**values):
        if "schedule" in values:
            raise KeyboardInterrupt
        save(**values)

    monkeypatch.setattr(worker, "_save_schedule", crash)
    with pytest.raises(KeyboardInterrupt):
        worker.set_schedule({})
    planned.restart()
    assert_nothing_comes_back(planned)


def test_a_broken_file_is_not_touched(planned):
    edit(planned, "\nbroken = \n")
    before = (planned.box.root / "vkbackup.toml").read_bytes()
    with pytest.raises(RefusedError, match="bad_settings"):
        planned.box.worker.set_schedule({"verify": NIGHTLY})
    assert (planned.box.root / "vkbackup.toml").read_bytes() == before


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
            {"schedule": {}, "next": {}, "timezone": "UTC+03:00", "version": rules_version({})},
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
    assert tomllib.loads(config.read_text("utf-8"))["schedule"] == {"retry": weekly}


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
