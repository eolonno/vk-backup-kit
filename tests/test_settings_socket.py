"""`/settings` on the socket of the worker: what the web app reads and saves."""

from __future__ import annotations

import errno
import hashlib
import json
import tomllib

import pytest

from tests.test_control import Control, control  # noqa: F401
from tests.test_schedule import BY_HAND, NIGHTLY, in_file, older, planned  # noqa: F401
from vkbackup import settings_file
from vkbackup import worker as worker_module
from vkbackup.errors import RefusedError
from vkbackup.settings_edit import EditError

# ruff: noqa: F811


def config_of(planned):
    return planned.box.root / "vkbackup.toml"


def save(worker, **change):
    return worker.set_settings({"version": worker.settings()["version"], **change})


def test_tells_values_sources_and_the_text(planned, monkeypatch):
    monkeypatch.setenv("VKBACKUP_VIEWER_TIMEZONE", "UTC")
    answer = planned.box.worker.settings()
    found = {s["key"]: s for s in answer["settings"]}
    assert found["viewer.timezone"]["variable"] == "VKBACKUP_VIEWER_TIMEZONE"
    assert found["fetch.interval_s"]["editable"] and not found["storage.backend"]["editable"]
    assert answer["text"] == config_of(planned).read_text("utf-8")
    assert answer["writable"] is True
    json.dumps(answer, allow_nan=False)


def test_never_tells_a_password(planned):
    config = config_of(planned)
    config.write_text(config.read_text("utf-8") + "\n# token=hunter2\n", "utf-8")
    assert "hunter2" not in json.dumps(planned.box.worker.settings())


def test_saves_values_and_text(planned):
    worker = planned.box.worker
    version = save(worker, values={"export.owner_name": "Olga"})
    assert tomllib.loads(config_of(planned).read_text("utf-8"))["export"]["owner_name"] == "Olga"
    assert version == worker.settings()["version"]
    save(worker, text=worker.settings()["text"].replace('"Olga"', '"Ivan"'))
    planned.tick()
    assert worker.cfg.export.owner_name == "Ivan"


def test_an_old_page_overwrites_nothing(planned):
    worker = planned.box.worker
    version = worker.settings()["version"]
    save(worker, values={"export.owner_name": "Olga"})
    before = config_of(planned).read_bytes()
    with pytest.raises(RefusedError, match="changed"):
        worker.set_settings({"version": version, "values": {"export.owner_name": "Ivan"}})
    assert config_of(planned).read_bytes() == before


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"values": {"storage.backend": "rclone"}}, "protected"),
        ({"values": {"export.timezone": "Nowhere/At all"}}, "invalid"),
        ({"values": {"fetch.interval_s": float("inf")}}, "invalid"),
        ({"values": {"viewer.timezone": "UTC"}}, "locked"),
        ({"text": "[export]\ntimezone = "}, "invalid"),
        ({"text": ""}, "protected"),
    ],
)
def test_says_why_not(planned, monkeypatch, change, code):
    monkeypatch.setenv("VKBACKUP_VIEWER_TIMEZONE", "UTC+01:00")
    before = config_of(planned).read_bytes()
    with pytest.raises(EditError) as caught:
        save(planned.box.worker, **change)
    assert caught.value.code == code
    assert config_of(planned).read_bytes() == before


def test_a_mistake_behind_a_variable_is_found(planned, monkeypatch):
    monkeypatch.setenv("VKBACKUP_VIEWER_TIMEZONE", "UTC")
    text = planned.box.worker.settings()["text"] + '\n[viewer]\ntimezone = "Nowhere"\n'
    with pytest.raises(EditError, match=r"viewer\.timezone"):
        save(planned.box.worker, text=text)


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"version": "x"},
        {"values": {}},
        {"version": 1, "text": ""},
        {"version": "x", "text": 1},
        {"version": "x", "text": "", "values": {}},
    ],
)
def test_anything_else_is_an_error(planned, data):
    with pytest.raises(ValueError):
        planned.box.worker.set_settings(data)


@pytest.mark.parametrize(
    ("number", "code"), [(errno.EROFS, "read_only"), (errno.ENOSPC, "not_saved")]
)
def test_a_file_that_cannot_be_written(planned, monkeypatch, number, code):
    def fail(*_args, **_more):
        raise OSError(number, "no")

    monkeypatch.setattr(settings_file, "write_atomic", fail)
    with pytest.raises(RefusedError, match=code):
        save(planned.box.worker, values={"export.owner_name": "Olga"})


def test_the_file_of_the_image_is_not_writable(planned, tmp_path, monkeypatch):
    config = config_of(planned)
    copy = tmp_path / "copy.toml"
    copy.write_bytes(config.read_bytes())
    monkeypatch.setattr(settings_file, "_IMAGE_FILE", config.resolve())
    monkeypatch.setattr(settings_file, "_IMAGE_COPY", copy)
    assert planned.box.worker.settings()["writable"] is False


def test_a_broken_file(planned):
    version = planned.box.worker.settings()["version"]
    config_of(planned).write_text("broken = ", "utf-8")
    with pytest.raises(RefusedError, match="bad_settings"):
        planned.box.worker.settings()
    with pytest.raises(RefusedError, match="changed"):
        planned.box.worker.set_settings({"version": version, "values": {"export.owner_name": "x"}})


def test_a_schedule_in_the_text_counts_and_never_comes_back(planned):
    older(planned, {"retry": {**NIGHTLY, "on": 0}})
    worker = planned.box.worker
    text = worker.settings()["text"]
    save(worker, text=text + '\n[schedule.verify]\nevery = "day"\ntime = "05:00"\n')
    save(worker, text=text)  # before the worker has looked at the file
    planned.tick()
    planned.tick()
    assert planned.tick(48) == [] and in_file(planned) == {}


def assert_nothing_runs(planned):
    planned.tick()
    planned.tick()
    assert planned.tick(48) == [] and planned.tick() == [] and in_file(planned) == {}


def test_a_rule_by_hand_that_the_text_removes_brings_no_older_one_back(planned):
    older(planned, {"retry": {**NIGHTLY, "on": 0}})
    text = planned.box.worker.settings()["text"]
    config = config_of(planned)
    config.write_text(config.read_text("utf-8") + BY_HAND, "utf-8")
    save(planned.box.worker, text=text)
    assert_nothing_runs(planned)


def test_a_rule_from_the_text_that_is_removed_by_hand_brings_no_older_one_back(planned):
    older(planned, {"retry": {**NIGHTLY, "on": 0}})
    before = config_of(planned).read_text("utf-8")
    save(planned.box.worker, text=planned.box.worker.settings()["text"] + BY_HAND)
    config_of(planned).write_text(before, "utf-8")
    assert_nothing_runs(planned)


def test_a_failed_save_does_not_lose_older_rules(planned, monkeypatch):
    older(planned, {"verify": {**NIGHTLY, "on": 0}})
    worker = planned.box.worker

    def fail(*_args, **_more):
        raise OSError(errno.EROFS, "no")

    monkeypatch.setattr(settings_file, "write_atomic", fail)
    with pytest.raises(RefusedError, match="read_only"):
        save(worker, text=worker.settings()["text"] + BY_HAND)
    assert worker.schedule()["schedule"].keys() == {"verify"}


def test_over_the_socket(control: Control):
    with control:
        status, answer = control.call("GET", "/settings")
        assert status == 200
        change = {"version": answer["version"], "values": {"export.owner_name": "Olga"}}
        status, saved = control.call("POST", "/settings", change)
        assert status == 200 and saved["ok"] is True
        assert control.call("POST", "/settings", change) == (409, {"error": "changed"})
        change = {"version": saved["version"], "values": {"worker.socket": "x"}}
        assert control.call("POST", "/settings", change) == (
            422,
            {"error": "protected", "detail": "worker.socket"},
        )
        for body in ({}, b"{", {"version": "x", "text": 1}):
            assert control.call("POST", "/settings", body) == (400, {"error": "bad_request"})
        plain = {"Content-Type": "text/plain"}
        assert control.call("POST", "/settings", {}, **plain) == (415, {"error": "not_json"})
        text = control.call("GET", "/settings")[1]["text"]
        long = {"version": saved["version"], "text": text + "# x\n" * 25_000}
        assert control.call("POST", "/settings", long)[0] == 200  # more than other requests
        assert control.call("POST", "/settings", {"text": "x" * 260_000})[0] == 413
        assert control.call("POST", "/jobs", {"x": "x" * 60_000})[0] == 413


def test_the_version_says_nothing_about_the_file(planned):
    data = config_of(planned).read_bytes()
    assert planned.box.worker.settings()["version"] != hashlib.sha256(data).hexdigest()


def between_looking_and_starting(planned, monkeypatch, change) -> None:
    worker, note = planned.box.worker, planned.box.worker._note_rules

    def note_and_change():
        note()
        monkeypatch.setattr(worker, "_note_rules", note)
        change(worker)

    monkeypatch.setattr(worker, "_note_rules", note_and_change)


def test_a_rule_removed_just_before_its_start_does_not_run(planned, monkeypatch):
    text = planned.box.worker.settings()["text"]
    save(planned.box.worker, text=text + BY_HAND)
    planned.tick()
    between_looking_and_starting(planned, monkeypatch, lambda w: save(w, text=text))
    assert planned.tick(48) == []
    assert planned.box.worker.schedule()["schedule"] == {}
    assert_nothing_runs(planned)


def test_a_rule_added_just_before_the_start_waits_for_its_time(planned, monkeypatch):
    planned.tick()
    between_looking_and_starting(
        planned, monkeypatch, lambda w: save(w, text=w.settings()["text"] + BY_HAND)
    )
    assert planned.tick(48) == [] and planned.tick() == []
    assert planned.tick(24) == ["fetch --retry-failed"]


def test_the_schedule_is_right_at_once(planned):
    worker = planned.box.worker
    save(worker, text=worker.settings()["text"] + BY_HAND)
    assert worker.schedule()["schedule"].keys() == {"retry"}


def test_a_full_state_disk_undoes_the_save(planned, monkeypatch):
    older(planned, {"retry": {**NIGHTLY, "on": 0}})
    before = config_of(planned).read_bytes()

    def fail(*_args, **_more):
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(worker_module, "write_json_atomic", fail)
    with pytest.raises(RefusedError, match="not_saved"):
        save(planned.box.worker, text=planned.box.worker.settings()["text"] + BY_HAND)
    assert config_of(planned).read_bytes() == before


def test_a_huge_number_gets_an_answer(control: Control):
    with control:
        version = control.call("GET", "/settings")[1]["version"]
        for value in (10**400, 10**20):
            change = {"version": version, "values": {"fetch.interval_s": value}}
            assert control.call("POST", "/settings", change)[0] == 422
        text = f"[fetch]\ninterval_s = 1{'0' * 400}\n"
        assert control.call("POST", "/settings", {"version": version, "text": text})[0] in (
            400,
            422,
        )


def test_a_huge_number_in_the_file_gets_an_answer_too(control: Control):
    with control:
        config = control.box.root / "vkbackup.toml"
        config.write_text(
            f"{config.read_text('utf-8')}\n[fetch]\ninterval_s = 1{'0' * 400}\n", "utf-8"
        )
        assert control.call("GET", "/settings") == (409, {"error": "bad_settings"})
        assert control.call("POST", "/schedule", {})[0] in (400, 409)


def test_an_undo_that_fails_is_logged(planned, monkeypatch, caplog):
    text = planned.box.worker.settings()["text"]
    write = settings_file.write_atomic

    def fail(*_args, **_more):
        monkeypatch.setattr(settings_file, "write_atomic", fail)
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(settings_file, "write_atomic", write)
    monkeypatch.setattr(worker_module, "write_json_atomic", fail)
    with pytest.raises(RefusedError, match="not_saved"):
        save(planned.box.worker, text=text + BY_HAND)
    assert "could not be put back" in caplog.text
