"""A signal can arrive at any moment, also while the program waits for exactly that signal."""

from __future__ import annotations

import io
import os
import select
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress

import pytest

from vkbackup import cli
from vkbackup.errors import Interrupted
from vkbackup.fetcher import Fetcher
from vkbackup.util import StopFlag
from vkbackup.worker import Worker

#: Calls `set` before every single line of `wait`, as a signal handler could. In a process of its
#: own, because a mistake here means that it never ends.
AT_EVERY_LINE = """
import sys
from vkbackup.util import StopFlag

flag, lines = StopFlag(), 0

def trace(frame, event, _arg):
    global lines
    if frame.f_code.co_name == "set":
        return None
    if event == "line":
        lines += 1
        flag.set()
    return trace

sys.settrace(trace)
flag.wait(0.05)
sys.settrace(None)
assert lines and flag.is_set()
"""


def test_a_signal_while_waiting_does_not_block():
    subprocess.run([sys.executable, "-c", AT_EVERY_LINE], check=True, timeout=20)


def test_waiting_ends_with_the_flag_or_the_time():
    flag = StopFlag()
    begun = time.monotonic()
    assert flag.wait(0.2) is False
    assert 0.2 <= time.monotonic() - begun < 5
    assert flag.wait(0) is False and flag.wait(-1) is False
    threading.Timer(0.1, flag.set).start()
    begun = time.monotonic()
    assert flag.wait(30) is True and flag.is_set()
    assert time.monotonic() - begun < 5
    assert flag.wait(30) is True


def test_the_commands_use_it(project, monkeypatch):
    seen = []
    monkeypatch.setattr(Worker, "run", lambda self: seen.append(self.stop))
    monkeypatch.setattr(Fetcher, "run", lambda self, *_a, **_k: seen.append(self.stop) or 1 / 0)
    project.run("index")
    path = project.root / "vkbackup.toml"
    path.write_text(
        path.read_text() + '\n[publish]\npath = "o.sqlite"\n[worker]\nimport_dir = "import"\n'
    )
    assert cli.main(["-c", str(path), "worker"]) == 0
    with suppress(ZeroDivisionError):
        project.run("fetch")
    assert [type(stop) for stop in seen] == [StopFlag, StopFlag]


def test_the_second_ctrl_c_stops_at_once(caplog):
    flag = StopFlag()
    with cli._graceful_stop(flag):
        signal.raise_signal(signal.SIGINT)
        assert flag.is_set()
        with pytest.raises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGINT)
    assert caplog.records == []  # the signal may come while a line is being logged


def test_the_first_ctrl_c_is_answered_in_a_terminal(monkeypatch):
    ours, theirs = os.openpty()
    with os.fdopen(ours, "rb", buffering=0) as screen, os.fdopen(theirs, "w") as terminal:
        monkeypatch.setattr(sys, "stderr", terminal)
        with cli._graceful_stop(StopFlag()):
            signal.raise_signal(signal.SIGTERM)
        assert select.select([screen], [], [], 5)[0], "nothing was written"
        assert b"press Ctrl-C again" in screen.read(1000)


def test_a_stop_ends_a_pause(project, monkeypatch):
    sleeps, seen = [], []
    real = cli.PoliteClient

    def client(*args, sleep, **more):
        sleeps.append(sleep)
        return real(*args, sleep=sleep, **more)

    def run(self, *_args, **_more):
        self.stop.set()
        with pytest.raises(Interrupted):
            sleeps[0](600)
        seen.append(True)

    monkeypatch.setattr(cli, "PoliteClient", client)
    monkeypatch.setattr(Fetcher, "run", run)
    project.run("index")
    project.run("fetch")
    assert seen == [True]


class NoFile(io.StringIO):
    def isatty(self):
        return True


@pytest.mark.parametrize("kind", ["none", "closed", "no file"])
def test_an_unusual_stderr_does_not_matter(monkeypatch, kind):
    stream = None if kind == "none" else NoFile()
    if stream and kind == "closed":
        stream.close()
        monkeypatch.setattr(NoFile, "isatty", io.StringIO.isatty)
    flag = StopFlag()
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stderr", stream)
        with cli._graceful_stop(flag):
            signal.raise_signal(signal.SIGTERM)
    assert flag.is_set()


def test_no_hint_goes_into_a_file(monkeypatch, tmp_path):
    with (tmp_path / "log").open("w") as stream:
        monkeypatch.setattr(sys, "stderr", stream)
        with cli._graceful_stop(StopFlag()):
            signal.raise_signal(signal.SIGTERM)
    assert (tmp_path / "log").read_bytes() == b""
