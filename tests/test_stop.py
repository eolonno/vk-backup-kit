"""A signal can arrive at any moment, also while the program waits for exactly that signal."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from contextlib import suppress

from vkbackup import cli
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
