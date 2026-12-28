"""Times at which the worker starts a job by itself. Empty unless the user sets some.

This module only calculates; `worker.py` starts the jobs and remembers when it did.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

#: What can be planned: trying missing and failed downloads again, and checking the stored files.
ACTIONS = ("retry", "verify")
#: The largest day for each kind of rule: Monday to Sunday, and days that every month has.
_LAST_DAY = {"day": 0, "week": 7, "month": 28}
_TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


@dataclass(frozen=True, slots=True)
class Rule:
    every: str = ""
    on: int = 0  # 1 is Monday or the first of the month; 0 if it is every day
    time: str = ""


@dataclass(frozen=True, slots=True)
class ScheduleConfig:
    """`[schedule]` in the settings file."""

    retry: Rule | None = None
    verify: Rule | None = None

    def rules(self) -> dict[str, Rule]:
        found = {action: getattr(self, action) for action in ACTIONS}
        return {action: rule for action, rule in found.items() if rule}


def as_tables(rules: Mapping[str, Rule]) -> dict[str, dict[str, Any]]:
    """As they are written in the file, without a day that has no meaning."""
    return {
        action: {key: value for key, value in asdict(rule).items() if value}
        for action, rule in rules.items()
    }


def rules_version(rules: Mapping[str, Rule]) -> str:
    """Changes with the rules, but not with the rest of the file."""
    text = json.dumps(as_tables(rules), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def parse_schedule(data: object) -> dict[str, Rule]:
    """ValueError for anything that is not exactly a schedule."""
    if not isinstance(data, dict) or data.keys() - set(ACTIONS):
        raise ValueError("unknown jobs")
    return {action: _parse_rule(rule) for action, rule in data.items()}


def _parse_rule(data: Any) -> Rule:
    if not isinstance(data, dict) or data.keys() - {"every", "on", "time"}:
        raise ValueError("unknown fields")
    every, on, clock = data.get("every"), data.get("on", 0), data.get("time")
    if not isinstance(every, str) or every not in _LAST_DAY:
        raise ValueError("every must be 'day', 'week' or 'month'")
    last = _LAST_DAY[every]
    if type(on) is not int or not min(1, last) <= on <= last:  # True is an int too
        raise ValueError("on must be 1 to 7 for 'week', 1 to 28 for 'month', absent for 'day'")
    if not isinstance(clock, str) or not _TIME.fullmatch(clock):
        raise ValueError("time must be like '03:00'")
    return Rule(every, on, clock)


def last_due(rule: Rule, now: float, tz: tzinfo) -> float:
    """The latest time of this rule that is not after `now`."""
    return _search(rule, now, tz, -1)


def next_due(rule: Rule, now: float, tz: tzinfo) -> float:
    """The first time of this rule after `now`."""
    return _search(rule, now, tz, 1)


def _search(rule: Rule, now: float, tz: tzinfo, step: int) -> float:
    today = datetime.fromtimestamp(now, tz).date()
    # Begins one day on the other side: a time that a change of the clocks skips moves forward.
    for n in range(-1, 33):
        day = today + timedelta(days=n * step)
        if not _matches(rule, day):
            continue
        due = datetime.combine(day, time.fromisoformat(rule.time), tz).timestamp()
        if (due > now) == (step > 0):
            return due
    raise AssertionError("every rule has a time within a month")


def _matches(rule: Rule, day: date) -> bool:
    if rule.every == "week":
        return day.isoweekday() == rule.on
    return rule.every == "day" or day.day == rule.on
