"""The control socket of the worker: a fixed list of actions, and nothing private in the answers."""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

from tests.conftest import VOICE, A, B, C, jpeg
from tests.test_worker import Box
from vkbackup import control as control_module
from vkbackup import worker as worker_module
from vkbackup.config import load_config
from vkbackup.errors import ConfigError, RefusedError, VkBackupError
from vkbackup.locking import state_lock
from vkbackup.worker import Worker


class Control:
    """A worker that runs in a thread, and a client for its socket."""

    def __init__(self, box: Box, path: Path) -> None:
        self.box, self.path = box, path
        self.requests = box.root / "requests.txt"
        config = box.root / "vkbackup.toml"
        text = config.read_text().replace("settle_s = 30", "settle_s = 0")
        config.write_text(text.replace("[worker]\n", f'[worker]\nsocket = "{path}"\n'))
        self.worker = Worker(load_config(config, env={}), config)
        self.thread = threading.Thread(target=self.worker.run)

    def __enter__(self) -> Control:
        self.thread.start()
        self.until(self.ready)
        return self

    def __exit__(self, *_exc: object) -> None:
        self.worker.stop.set()
        self.thread.join(90)
        assert not self.thread.is_alive()

    def until(self, check, seconds: float = 40):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if value := check():
                return value
            time.sleep(0.05)
        raise AssertionError("it never happened")

    def ready(self) -> bool:
        try:
            return self.status()["state"] != "starting"
        except (FileNotFoundError, ConnectionError):  # none yet, an old one, or it is full
            return False

    def call(self, method: str, path: str, body: object = None, **headers: str):
        connection = http.client.HTTPConnection("worker", timeout=10)
        connection.sock = socket.socket(socket.AF_UNIX)
        connection.sock.settimeout(10)
        connection.sock.connect(str(self.path))
        data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
        connection.request(method, path, data, {"Content-Type": "application/json", **headers})
        reply = connection.getresponse()
        answer = json.loads(reply.read())
        connection.close()
        return reply.status, answer

    def status(self) -> dict:
        return self.call("GET", "/status")[1]

    def imported(self) -> None:
        self.box.drop()
        self.until(lambda: self.status()["state"] == "idle")

    def job(self, **body: object) -> dict:
        before = self.status()["last_job"]
        assert self.call("POST", "/jobs", body) == (202, {"ok": True})
        return self.until(
            lambda: (
                (s := self.status())["job"] is None and s["last_job"] != before and s["last_job"]
            )
        )


#: The worker starts commands as processes, where the fakes of the other tests do not reach.
#: Without this, `fetch` would contact the real servers.
OFFLINE = """
import io
import requests

def send(self, request, **_more):
    with open({log!r}, "a") as log:
        log.write(request.url + "\\n")
    reply = requests.Response()
    reply.status_code, reply.url, reply.request = 200, request.url, request
    reply.raw = io.BytesIO(bytes.fromhex({body!r}))
    return reply

requests.adapters.HTTPAdapter.send = send
"""


@pytest.fixture
def control(project, monkeypatch):
    folder = Path(tempfile.mkdtemp(prefix="vk"))  # the path of a socket must be short
    control = Control(Box(project, monkeypatch), folder / "s")
    offline = project.root / "offline"
    offline.mkdir()
    text = OFFLINE.format(log=str(control.requests), body=jpeg("red").hex())
    (offline / "sitecustomize.py").write_text(text)
    monkeypatch.setenv("PYTHONPATH", str(offline))
    yield control
    shutil.rmtree(folder)


def test_a_full_cycle(control):
    with control:
        assert control.status()["state"] == "waiting" and control.status()["version"]
        assert control.call("POST", "/jobs", {"action": "fetch"}) == (409, {"error": "no_catalog"})
        control.imported()
        assert not control.requests.exists()  # none without being asked
        for action in ("fetch", "retry", "verify", "metadata"):
            assert control.job(action=action)["action"] == action
        assert set(control.requests.read_text().split()) == {A, B, C, VOICE}
        assert control.box.project.statuses()["verified"] >= 3
        status, answer = control.call("GET", "/runs")
        assert status == 200
        assert {run["command"] for run in answer["runs"]} == {
            "index", "fetch", "verify", "metadata",
        }  # fmt: skip
        assert all(run["result"] and run["started_at"] for run in answer["runs"])
    assert not control.path.exists()


def test_commands_are_built_from_fixed_parts(control):
    with control:
        control.imported()
        control.box.commands.clear()
        control.job(action="fetch", kinds=["photo", "voice"])
        control.job(action="retry")
    assert control.box.commands[:2] == [
        ["fetch", "--kinds=photo,voice"],
        ["fetch", "--retry-failed"],
    ]


@pytest.mark.parametrize(
    "body",
    [
        {},
        [],
        "fetch",
        b"{",
        b"[" * 9000,
        b"\xff",
        {"action": "serve"},
        {"action": ["fetch"]},
        {"action": "fetch", "session": True},
        {"action": "fetch", "kinds": "photo"},
        {"action": "fetch", "kinds": ["--session"]},
        {"action": "fetch", "kinds": [["photo"]]},
        {"action": "verify", "kinds": ["photo"]},
        {"action": "verify", "chats": [1]},
        {"action": "fetch", "chats": 1},
        {"action": "fetch", "chats": []},
        {"action": "fetch", "chats": ["1"]},
        {"action": "fetch", "chats": [True]},
        {"action": "fetch", "chats": [1.0]},
        {"action": "fetch", "chats": [2**63]},
        {"action": "fetch", "chats": [1] * 2001},
    ],
)
def test_anything_else_is_refused(control, body):
    with control:
        control.imported()
        control.box.commands.clear()
        status, answer = control.call("POST", "/jobs", body)
        assert status == 400 and set(answer) == {"error"}
        assert control.status()["job"] is None
    assert not control.box.commands


def test_a_request_that_is_too_large_is_refused(control):
    with control:
        body = b'{"action": "import"}' + b" " * 40_000  # correct, except for its size
        assert control.call("POST", "/jobs", body) == (413, {"error": "too_large"})
        assert control.status()["last_job"] is None


def test_unknown_addresses_and_methods(control):
    with control:
        assert control.call("GET", "/nope")[0] == 404
        assert control.call("GET", "/jobs")[0] == 404
        assert control.call("POST", "/status", {})[0] == 404
        assert (
            control.call("POST", "/jobs", {"action": "fetch"}, **{"Content-Type": "text/plain"})[0]
            == 415
        )


def slow(monkeypatch, seconds=60):
    """Every command but the import takes its time, and ends when it is asked to."""
    original = Worker._command

    def command(worker, *args):
        real = original(worker, *args)
        return real if args[0] == "index" else ["sleep", str(seconds)]

    monkeypatch.setattr(Worker, "_command", command)


def test_one_job_at_a_time_and_stop(control, monkeypatch):
    slow(monkeypatch)
    with control:
        assert control.call("POST", "/stop") == (409, {"error": "no_job"})
        control.imported()
        assert control.call("POST", "/jobs", {"action": "fetch"})[0] == 202
        assert control.call("POST", "/jobs", {"action": "verify"}) == (409, {"error": "busy"})
        control.until(lambda: control.status()["state"] == "fetching")
        assert control.status()["job"]["action"] == "fetch"
        started = time.monotonic()
        assert control.call("POST", "/stop") == (202, {"ok": True})
        control.until(lambda: control.status()["job"] is None)
        assert time.monotonic() - started < 20
        assert control.status()["last_job"]["result"] == "stopped"
        control.until(lambda: control.status()["state"] == "idle")
        assert control.call("POST", "/jobs", {"action": "verify"})[0] == 202  # not stopped as well
        control.until(lambda: control.status()["state"] == "verifying")


def test_a_command_by_hand_is_not_disturbed(control):
    with control:
        control.imported()
        with state_lock(control.box.root / "state"):
            assert control.call("POST", "/jobs", {"action": "fetch"}) == (409, {"error": "busy"})
        assert control.status()["job"] is None


@pytest.mark.parametrize(
    ("code", "result"), [(0, "done"), (1, "errors"), (2, "paused"), (3, "failed"), (-9, "failed")]
)
def test_how_a_job_ended(control, monkeypatch, code, result):
    original = Worker._run

    def run(worker, *args, **more):
        return code if args[0] == "verify" else original(worker, *args, **more)

    monkeypatch.setattr(Worker, "_run", run)
    with control:
        control.imported()
        assert control.job(action="verify")["result"] == result


def test_a_bug_during_a_job_does_not_block_the_next(control, monkeypatch):
    original = Worker._run

    def run(worker, *args, **more):
        if args[0] == "verify":
            raise RuntimeError("bug")
        return original(worker, *args, **more)

    monkeypatch.setattr(Worker, "_run", run)
    with control:
        control.imported()
        assert control.job(action="verify")["result"] == "failed"
        assert control.job(action="metadata")["action"] == "metadata"


def test_import_tries_a_bad_archive_again(control):
    with control:
        control.imported()
        data = control.box.archive.read_bytes()
        control.box.drop("bad.zip", data[: len(data) // 2])
        control.until(lambda: control.status()["error"] == "archive")
        count = len(control.box.commands)
        assert control.job(action="import")["result"] == "failed"
        assert len(control.box.commands) > count


def test_answers_have_nothing_private(control, monkeypatch):
    with control:
        control.imported()
        monkeypatch.setattr(
            "vkbackup.catalog.Catalog.recent_runs",
            lambda *_: [
                {
                    "run_id": "../../secret",
                    "command": "fetch",
                    "started_at": "2026-01-01T00:00:00+00:00",
                    "finished_at": None,
                    "status": "failed: cannot read /home/me/Alice for Alice",
                }
            ],
        )
        runs = control.call("GET", "/runs")[1]["runs"]
        assert runs[0]["result"] == "failed"
        text = json.dumps([runs, control.status()])
    for private in ("Alice", "home", "secret", str(control.box.root), "https"):
        assert private not in text


def test_runs_without_a_catalog(control):
    with control:
        assert control.call("GET", "/runs") == (200, {"runs": []})


def test_the_socket_is_private_and_replaces_an_old_one(control):
    old = socket.socket(socket.AF_UNIX)
    old.bind(str(control.path))
    old.close()  # as after a crash: the file stays
    with control:
        control.until(lambda: stat.S_IMODE(control.path.stat().st_mode) == 0o600)
        assert control.status()["state"] == "waiting"


def test_another_file_is_not_replaced(control):
    control.path.write_text("mine")
    control.worker.stop.set()  # so that a mistake fails here and does not wait
    with pytest.raises(ConfigError, match=r"worker\.socket"):
        control.worker.run()
    assert control.path.read_text() == "mine"


def test_a_path_that_is_too_long_is_explained(control):
    config = control.box.root / "vkbackup.toml"
    config.write_text(config.read_text().replace(str(control.path), f"/{'x' * 200}"))
    with pytest.raises(ConfigError, match=r"worker\.socket"):
        Worker(load_config(config, env={}), config).run()


def test_a_silent_client_does_not_block_others(control):
    with control:
        silent = socket.socket(socket.AF_UNIX)
        silent.connect(str(control.path))
        assert control.status()["state"] == "waiting"
        silent.close()


def test_a_stopped_import_does_not_begin_again_by_itself(control, monkeypatch):
    with control:
        control.imported()
        data = control.box.archive.read_bytes()
        control.box.drop("bad.zip", data[: len(data) // 2])
        control.until(lambda: control.status()["error"] == "archive")
        original = Worker._command
        monkeypatch.setattr(Worker, "_command", lambda *_: ["sleep", "60"])
        assert control.call("POST", "/jobs", {"action": "import"})[0] == 202
        control.until(lambda: control.status()["state"] == "importing")
        assert control.call("POST", "/stop")[0] == 202
        control.until(lambda: control.status()["job"] is None)
        assert control.status()["last_job"]["result"] == "stopped"
        monkeypatch.setattr(Worker, "_command", original)
        control.box.commands.clear()
        time.sleep(3)  # the worker looks every second
        assert ["index"] not in control.box.commands
        assert control.job(action="import")["result"] == "failed"  # asked for, so tried again
        assert ["index"] in control.box.commands


def test_the_socket_cannot_be_moved_while_running(control):
    config = control.box.root / "vkbackup.toml"
    with control:
        config.write_text(config.read_text().replace(str(control.path), f"{control.path}2"))
        control.until(lambda: control.status()["error"] == "worker")  # visible, and still there
        assert not control.path.with_name("s2").exists()


def test_the_worker_can_be_imported_without_unix_sockets():
    code = "import socketserver; del socketserver.UnixStreamServer; import vkbackup.worker"
    subprocess.run([sys.executable, "-c", code], check=True)


def test_a_job_that_waits_for_a_command_by_hand_can_be_stopped(control):
    with control:
        control.imported()
        control.box.commands.clear()
        control.job(action="metadata")  # an earlier job must make no difference
        with state_lock(control.box.root / "state"):
            with control.worker._lock:  # accepted just before the command began
                control.worker._job = {"id": 7, "action": "fetch", "kinds": []}
            control.until(lambda: control.status()["state"] == "busy")
            assert control.call("POST", "/stop")[0] == 202
            control.until(lambda: control.status()["job"] is None, seconds=10)
            assert control.status()["last_job"]["result"] == "stopped"
    assert ["fetch"] not in control.box.commands


def test_an_import_stopped_before_it_begins_stays_stopped(control, monkeypatch):
    with control:
        control.imported()
        data = control.box.archive.read_bytes()
        control.box.drop("bad.zip", data[: len(data) // 2])
        control.until(lambda: control.status()["error"] == "archive")
        control.box.commands.clear()
        original = Worker._restore

        def restore(worker):  # the stop arrives before the import has a process
            if worker._job:
                worker.stop_job()
            return original(worker)

        monkeypatch.setattr(Worker, "_restore", restore)
        assert control.job(action="import")["result"] == "stopped"
        time.sleep(3)  # the worker looks every second
        assert ["index"] not in control.box.commands
        assert control.status()["error"] == "stopped"  # visible


def test_a_stop_does_not_hit_the_work_of_the_worker_itself(control, monkeypatch):
    original, begun, go_on = Worker._run, threading.Event(), threading.Event()

    def run(worker, *args, **more):
        if args[0] == "index":  # a job is accepted just before the import takes the lock
            begun.set()
            assert go_on.wait(20)
        return original(worker, *args, **more)

    monkeypatch.setattr(Worker, "_run", run)
    with control:
        try:
            control.box.drop()
            assert begun.wait(20)
            with control.worker._lock:
                control.worker._job = {"id": 7, "action": "fetch", "kinds": []}
            assert control.call("POST", "/stop")[0] == 202
            assert control.status()["job"] is None  # at once
            assert control.status()["last_job"]["result"] == "stopped"
        finally:
            go_on.set()
        control.until(lambda: control.status()["state"] == "idle")
        assert control.status()["counts"]["messages"] == 6
    assert ["fetch"] not in control.box.commands


def test_import_without_a_new_archive_after_a_restart(control):
    with control:
        control.imported()
    worker = Worker(control.worker.cfg, control.worker.config_path)
    worker.submit("import", [], [])
    worker.tick()
    assert worker.status()["last_job"]["result"] == "nothing"


def test_the_number_of_clients_is_limited(control):
    with control:
        before = threading.active_count()
        clients = [socket.socket(socket.AF_UNIX) for _ in range(100)]
        for client in clients:
            client.settimeout(10)
            client.connect(str(control.path))
        time.sleep(1)
        assert threading.active_count() - before <= 32
        for client in clients:
            client.close()
        control.until(control.ready)


def test_the_socket_of_another_worker_is_not_removed(control):
    with control:
        control.path.unlink()
        other = socket.socket(socket.AF_UNIX)
        other.bind(str(control.path))
    assert control.path.exists()
    other.close()


def test_the_socket_of_a_running_worker_is_not_replaced(control):
    with control:
        second = Worker(control.worker.cfg, control.worker.config_path)
        second.stop.set()
        with pytest.raises(ConfigError, match="another worker"):
            second.run()
        assert control.ready()


def test_after_a_stop_only_new_archives_are_imported(control):
    with control:
        control.imported()
        data = control.box.archive.read_bytes()
        for name in ("bad1.zip", "bad2.zip"):
            control.box.drop(name, data[: len(data) // 2])
            time.sleep(0.02)
        control.until(lambda: control.status()["error"] == "archive")
        with control.worker._lock:  # stopped before it begins
            control.worker.submit("import", [], [])
            control.worker.stop_job()
        control.until(lambda: control.status()["error"] == "stopped")
        control.box.commands.clear()
        new = control.box.drop("new.zip")
        os.utime(new, (time.time() + 5, time.time() + 5))
        control.until(lambda: ["index"] in control.box.commands)
        # The stopped ones are older than what is there now, so nobody needs them.
        control.until(lambda: control.status()["state"] == "idle")
        time.sleep(2)
        assert control.box.commands.count(["index"]) == 1


def test_no_downloads_into_half_an_import(control):
    with control:
        control.imported()
        control.worker._unfinished = True
        assert control.call("POST", "/jobs", {"action": "fetch"}) == (
            409, {"error": "import_unfinished"},
        )  # fmt: skip


def test_a_body_that_is_cut_off_is_refused(control):
    with control:
        body = b'{"action": "import"}'
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(20)
            client.connect(str(control.path))
            head = "POST /jobs HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: 50"
            client.sendall(f"{head}\r\n\r\n".encode() + body)
            client.shutdown(socket.SHUT_WR)
            assert b" 400 " in client.recv(1000)
        assert control.status()["last_job"] is None


def ahead(control, name: str, hours: int) -> Path:
    """An archive that is newer than everything before."""
    data = control.box.archive.read_bytes()
    part = control.box.root / name  # not in the folder before its date is right
    part.write_bytes(data)
    os.utime(part, (time.time() + hours * 3600,) * 2)
    return part.rename(control.box.inbox / name)


def stop_import_early(control, monkeypatch, then) -> None:
    """Stop an import job before its command begins, and do something right after that."""
    original = Worker._restore

    def restore(worker):
        if worker._job:
            worker.stop_job()
            then()
        return original(worker)

    control.box.commands.clear()
    monkeypatch.setattr(Worker, "_restore", restore)
    assert control.job(action="import")["result"] == "stopped"
    monkeypatch.setattr(Worker, "_restore", original)


def test_an_archive_that_arrives_after_the_stop_is_imported(control, monkeypatch):
    with control:
        control.imported()
        stop_import_early(control, monkeypatch, lambda: ahead(control, "new.zip", 1))
        control.until(lambda: ["index"] in control.box.commands)


def test_a_stop_is_remembered_while_the_folder_is_missing(control, monkeypatch):
    inbox, away = control.box.inbox, control.box.root / "away"
    with control:
        control.imported()
        control.box.drop("bad.zip", b"PK")
        control.until(lambda: control.status()["error"] == "archive")
        stop_import_early(control, monkeypatch, lambda: inbox.rename(away))
        time.sleep(2.5)
        away.rename(inbox)
        control.until(lambda: control.status()["error"] == "stopped")
        assert ["index"] not in control.box.commands


def settle(control, seconds: int) -> None:
    config = control.box.root / "vkbackup.toml"
    config.write_text(re.sub(r"settle_s = \d+", f"settle_s = {seconds}", config.read_text()))
    control.until(lambda: control.worker.cfg.worker.settle_s == seconds)


def test_an_import_can_be_stopped_while_its_archive_settles(control):
    with control:
        control.imported()
        settle(control, 600)
        control.box.commands.clear()
        ahead(control, "new.zip", 1)
        assert control.call("POST", "/jobs", {"action": "import"})[0] == 202
        control.until(lambda: control.status()["state"] == "copying")
        time.sleep(2.5)
        assert control.status()["job"]["action"] == "import"
        assert control.call("POST", "/stop")[0] == 202
        control.until(lambda: control.status()["error"] == "stopped", seconds=10)
        assert control.status()["last_job"]["result"] == "stopped"
    assert not control.box.commands


def test_an_import_waits_for_its_archive(control):
    with control:
        control.imported()
        settle(control, 2)
        ahead(control, "new.zip", 1)
        assert control.job(action="import")["result"] == "done"


def test_a_stop_just_as_an_import_ends(control, monkeypatch):
    original = Worker._run

    def run(worker, *args, **more):
        code = original(worker, *args, **more)
        if args[0] == "index" and worker._job:
            worker.stop_job()
        return code

    with control:
        control.imported()
        settle(control, 600)  # so that only the job imports them
        ahead(control, "one.zip", 1)
        ahead(control, "two.zip", 2)
        control.box.commands.clear()
        assert control.call("POST", "/jobs", {"action": "import"})[0] == 202
        control.until(lambda: control.worker._job_begun)
        monkeypatch.setattr(Worker, "_run", run)
        settle(control, 0)
        control.until(lambda: control.status()["job"] is None)
        assert control.status()["last_job"]["result"] == "done"  # as it was
        control.until(lambda: control.status()["error"] == "stopped")  # the second one
        time.sleep(2)
        assert control.box.commands.count(["index"]) == 1


def test_a_stop_of_another_job_holds_no_archive(control, monkeypatch):
    slow(monkeypatch)
    with control:
        control.imported()
        assert control.call("POST", "/jobs", {"action": "verify"})[0] == 202
        control.until(lambda: control.status()["state"] == "verifying")
        control.box.commands.clear()
        ahead(control, "new.zip", 1)
        assert control.call("POST", "/stop")[0] == 202
        control.until(lambda: ["index"] in control.box.commands)


def test_unknown_methods_get_json(control):
    with control:
        assert control.call("PUT", "/jobs") == (501, {"error": "bad_request"})


def test_a_stopped_archive_that_is_still_copied_stays_stopped(control):
    with control:
        control.imported()
        settle(control, 3)
        control.box.commands.clear()
        path = ahead(control, "new.zip", 1)
        assert control.call("POST", "/jobs", {"action": "import"})[0] == 202
        control.until(lambda: control.status()["state"] == "copying")
        assert control.call("POST", "/stop")[0] == 202
        for _ in range(3):  # it grows
            time.sleep(1)
            with path.open("ab") as file:
                file.write(b"x")
        time.sleep(4.5)
        assert control.status()["error"] == "stopped" and not control.box.commands
        path.unlink()  # another one with the same name, some time later
        ahead(control, "new.zip", 2)
        control.until(lambda: ["index"] in control.box.commands)


def test_an_import_that_waits_can_be_stopped_during_a_command_by_hand(control):
    with control:
        control.imported()
        settle(control, 600)
        ahead(control, "new.zip", 1)
        assert control.call("POST", "/jobs", {"action": "import"})[0] == 202
        control.until(lambda: control.status()["state"] == "copying")
        with state_lock(control.box.root / "state", wait_s=10):
            control.until(lambda: control.status()["state"] == "busy")
            assert control.call("POST", "/stop")[0] == 202
            control.until(lambda: control.status()["job"] is None, seconds=10)


def test_a_stop_works_if_the_folder_cannot_be_read(control, monkeypatch):
    slow(monkeypatch)
    with control:
        control.imported()
        assert control.call("POST", "/jobs", {"action": "verify"})[0] == 202
        control.until(lambda: control.status()["state"] == "verifying")

        def broken(_path):
            raise PermissionError("no")

        with monkeypatch.context() as patch:
            patch.setattr(Path, "iterdir", broken)
            assert control.call("POST", "/stop") == (202, {"ok": True})
        control.until(lambda: control.status()["job"] is None)
        assert control.status()["last_job"]["result"] == "stopped"


def test_a_file_that_disappears_hides_no_other(control, monkeypatch):
    control.box.drop("gone.zip")
    control.box.drop("here.zip")
    original = worker_module.fingerprint

    def fingerprint(path):
        if path.name == "gone.zip":
            raise FileNotFoundError(path)
        return original(path)

    monkeypatch.setattr(worker_module, "fingerprint", fingerprint)
    assert [path.name for path, _archive in control.worker._archives()] == ["here.zip"]


def test_only_the_chosen_chats_are_downloaded(control):
    with control:
        control.imported()
        control.box.commands.clear()
        assert control.job(action="fetch", chats=[-5, 7])["result"] == "done"
        assert not control.requests.exists()  # there are no such chats
        control.job(action="retry", kinds=["photo"], chats=[7])
    assert control.box.commands[:2] == [
        ["fetch", "--chats=-5,7"],
        ["fetch", "--retry-failed", "--kinds=photo", "--chats=7"],
    ]


def test_a_plan_says_what_a_download_would_do(control):
    def plan(**body: object) -> dict:
        status, answer = control.call("POST", "/plan", body)
        assert status == 200, answer
        return answer

    with control:
        assert control.call("POST", "/plan", {"action": "fetch"}) == (409, {"error": "no_catalog"})
        control.imported()
        everything = plan(action="fetch")
        assert everything == {"files": 4, "seconds": 0}  # the tests have no pauses
        assert plan(action="fetch", kinds=["voice"])["files"] == 1
        assert plan(action="fetch", chats=[7]) == {"files": 0, "seconds": 0}
        peers = [peer for (peer,) in control.box.project.sql("SELECT peer_id FROM conversations")]
        each = [plan(action="fetch", chats=[peer])["files"] for peer in peers]
        assert sum(each) == 4 and max(each) <= 4
        assert plan(action="fetch", chats=peers) == everything
        assert not control.requests.exists()  # a plan asks nobody
        assert control.status()["last_job"] is None
        control.job(action="fetch")
        assert plan(action="fetch")["files"] == 0


@pytest.mark.parametrize("body", [{}, {"action": "verify"}, {"action": "fetch", "chats": ["x"]}])
def test_a_wrong_plan_is_refused(control, body):
    with control:
        control.imported()
        assert control.call("POST", "/plan", body) == (400, {"error": "bad_request"})


def test_the_plan_of_a_retry_counts_failed_files(control):
    with control:
        control.imported()
        control.job(action="fetch")
        assert control.box.project.statuses()["not_a_file"] == 1  # the voice message is no audio
        assert control.call("POST", "/plan", {"action": "fetch"})[1]["files"] == 0
        assert control.call("POST", "/plan", {"action": "retry"})[1]["files"] == 1


def test_no_plan_during_a_half_import(control):
    with control:
        control.imported()
        control.worker._unfinished = True
        answer = control.call("POST", "/plan", {"action": "fetch"})
        control.worker._unfinished = False
    assert answer == (409, {"error": "import_unfinished"})


def test_a_plan_during_the_first_import_is_refused(control):
    with control:
        control.imported()
        with closing(sqlite3.connect(control.worker.catalog)) as db, db:
            db.execute("INSERT INTO meta VALUES('import_running', '1')")
        assert not control.worker._unfinished  # the worker looks only after the command
        answer = control.call("POST", "/plan", {"action": "fetch"})
        with closing(sqlite3.connect(control.worker.catalog)) as db, db:
            db.execute("DELETE FROM meta WHERE key = 'import_running'")
    assert answer == (409, {"error": "import_unfinished"})


@pytest.mark.parametrize("error", [sqlite3.DatabaseError("x"), VkBackupError("x"), OSError("x")])
def test_a_plan_that_is_not_possible_has_its_own_error(control, monkeypatch, error):
    def fail(*_args):
        raise error

    with control:
        control.imported()
        monkeypatch.setattr(worker_module, "estimate", fail)
        assert control.call("POST", "/plan", {"action": "fetch"}) == (
            409,
            {"error": "plan_failed"},
        )


def test_one_plan_at_a_time(control, monkeypatch):
    running, most = [], []

    def count(*_args):
        running.append(1)
        most.append(len(running))
        time.sleep(0.2)
        running.pop()
        return {"files": 0, "seconds": 0}

    with control:
        control.imported()
        monkeypatch.setattr(worker_module, "estimate", count)
        body = {"action": "fetch"}
        threads = [
            threading.Thread(target=control.call, args=("POST", "/plan", body)) for _ in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert most == [1, 1, 1, 1]


def test_a_stop_with_a_number_ends_only_that_job(control, monkeypatch):
    slow(monkeypatch)
    with control:
        control.imported()
        assert control.call("POST", "/jobs", {"action": "verify"})[0] == 202
        job = control.until(lambda: control.status()["job"])
        control.until(lambda: control.status()["state"] == "verifying")
        for other in (job["id"] - 1, job["id"] + 1):
            assert control.call("POST", "/stop", {"id": other}) == (409, {"error": "no_job"})
        assert not control.worker._stop_job.is_set()
        assert control.status()["job"] == job
        assert control.call("POST", "/stop", {"id": job["id"]}) == (202, {"ok": True})
        control.until(lambda: control.status()["job"] is None)
        assert control.status()["last_job"]["result"] == "stopped"


def test_a_stop_for_another_job_holds_no_archive(control):
    worker = control.worker
    control.box.drop()
    worker.submit("import", [], [])
    with pytest.raises(RefusedError, match="no_job"):
        worker.stop_job(worker.status()["job"]["id"] + 1)
    assert not worker._held and worker.status()["job"]


@pytest.mark.parametrize(
    "body", [b"{", [], {"id": "1"}, {"id": True}, {"id": None}, {"id": 1.0}, {"job": 1}]
)
def test_a_wrong_stop_is_refused(control, monkeypatch, body):
    slow(monkeypatch)
    with control:
        control.imported()
        control.call("POST", "/jobs", {"action": "verify"})
        assert control.call("POST", "/stop", body) == (400, {"error": "bad_request"})
        assert control.status()["job"]


def test_numbers_of_jobs_go_on_after_a_restart(control):
    first = control.worker
    first.submit("import", [], [])
    before = first.status()["job"]["id"]
    time.sleep(1.1)
    again = Worker(first.cfg, first.config_path)
    again.submit("import", [], [])
    assert again.status()["job"]["id"] > before


def test_numbers_of_jobs_go_on_after_a_quick_restart(control, monkeypatch):
    """Also if the clock was set back meanwhile."""
    first = control.worker
    first.submit("import", [], [])
    before = first.status()["job"]["id"]
    monkeypatch.setattr(worker_module.time, "time", lambda: 1_000_000.0)
    again = Worker(first.cfg, first.config_path)
    again.submit("import", [], [])
    assert again.status()["job"]["id"] > before


@pytest.mark.parametrize("number", ["7", True, None, 1.5, -5, 2**60])
def test_a_damaged_number_in_the_memory_is_ignored(control, number):
    first = control.worker
    (first.cfg.state.dir / "worker.json").write_text(json.dumps({"job": number}))
    again = Worker(first.cfg, first.config_path)
    again.submit("import", [], [])
    assert abs(again.status()["job"]["id"] - time.time()) < 100


def test_a_job_starts_also_if_its_number_cannot_be_saved(control, monkeypatch):
    def full(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(worker_module, "write_json_atomic", full)
    control.worker.submit("import", [], [])
    assert control.worker.status()["job"]


def test_a_stop_for_job_zero_is_not_for_any_job(control):
    control.worker.submit("import", [], [])
    with pytest.raises(RefusedError, match="no_job"):
        control.worker.stop_job(0)


@pytest.mark.parametrize("path", ["/stop", "/jobs"])
def test_a_body_without_a_length_is_refused(control, monkeypatch, path):
    """It would count as empty, and an empty stop ends any job."""
    slow(monkeypatch)
    with control:
        control.imported()
        control.call("POST", "/jobs", {"action": "verify"})
        with closing(socket.socket(socket.AF_UNIX)) as client:
            client.settimeout(10)
            client.connect(str(control.path))
            head = f"POST {path} HTTP/1.1\r\nHost: worker\r\nTransfer-Encoding: chunked\r\n\r\n"
            client.sendall(head.encode() + b'8\r\n{"id":1}\r\n0\r\n\r\n')
            assert b" 400 " in client.recv(1000)
        assert control.status()["job"]


def test_the_log_has_no_details_of_a_failed_plan(control, monkeypatch, caplog):
    def fail(*_args):
        raise VkBackupError("cannot read /home/me/secret")

    with control:
        control.imported()
        monkeypatch.setattr(worker_module, "estimate", fail)
        control.call("POST", "/plan", {"action": "fetch"})
    assert "VkBackupError" in caplog.text and "secret" not in caplog.text


def test_a_slow_disk_does_not_block_status_and_stop(control, monkeypatch):
    writing, go_on = threading.Event(), threading.Event()
    real = worker_module.write_json_atomic

    def slow(path, data, **more):
        if path.name == "worker.json" and "job" in data:
            writing.set()
            go_on.wait(20)
        real(path, data, **more)

    with control:
        control.imported()
        monkeypatch.setattr(worker_module, "write_json_atomic", slow)
        client = threading.Thread(target=control.call, args=("POST", "/jobs", {"action": "verify"}))
        client.start()
        try:
            assert writing.wait(10)
            begun = time.monotonic()
            assert control.status()["version"]
            control.call("POST", "/stop", {"id": 1})
            assert time.monotonic() - begun < 5
        finally:
            go_on.set()
            client.join(20)


@pytest.mark.parametrize(("saved", "used"), [(2**52 - 1, True), (2**52, False), (True, False)])
def test_a_saved_number_leaves_room_for_the_next_ones(control, saved, used):
    control.worker._memory_path.write_text(json.dumps({"job": saved}))
    again = Worker(control.worker.cfg, control.worker.config_path)
    assert (again._job_number == saved) is used


def test_the_number_zero_does_not_mean_any_job():
    assert control_module.parse_stop(b'{"id": 0}') == 0
    assert control_module.parse_stop(b"{}") is None


def test_a_damaged_header_is_refused(control):
    with control, closing(socket.socket(socket.AF_UNIX)) as client:
        client.settimeout(10)
        client.connect(str(control.path))
        client.sendall(
            b"POST /stop HTTP/1.1\r\nTransfer-Encoding : chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n"
        )
        assert b" 400 " in client.recv(1000)


def test_the_status_counts_the_imports(control):
    with control:
        before = control.status()["imports"]
        control.imported()
        assert control.status()["imports"] == before + 1


def test_two_lengths_are_refused(control):
    """The first one would count, and an empty body stops any job."""
    with control, closing(socket.socket(socket.AF_UNIX)) as client:
        client.settimeout(10)
        client.connect(str(control.path))
        lengths = b"Content-Length: 0\r\nContent-Length: 9\r\n"
        client.sendall(b"POST /stop HTTP/1.1\r\n" + lengths + b'\r\n{"id": 1}')
        assert b" 400 " in client.recv(1000)


def test_a_late_save_does_not_bring_back_an_older_number(control, monkeypatch):
    worker = control.worker
    monkeypatch.setattr(worker, "_require_catalog", lambda: None)
    real, late = worker._remember, [True]

    def remember(**values):
        if late:
            late.clear()
            worker._job = None  # the first job has ended, and the next one is faster
            worker.submit("verify", [], [])
        real(**values)

    monkeypatch.setattr(worker, "_remember", remember)
    worker.submit("verify", [], [])
    assert json.loads(worker._memory_path.read_text())["job"] == worker._job_number
