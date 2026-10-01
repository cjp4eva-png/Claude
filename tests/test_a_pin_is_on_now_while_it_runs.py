"""Block 40, section 1(a) (the check of f77132c, Finding 2; his 149): a pinned event, and a plan row that names its
event, say "on now" while it runs - by the rule the meta rows and the overlay's "Next" count from.

At 17:05 his time the Command Center said "Convergence · next at 17:00, every 3 hours" for his own pin, while the
overlay drew "Convergence · Lowland Shore · now · every 3 hours": the pinned rows and the rows a plan names its event
by took their words from the schedule's window that has not ended, not from ``compass.overlay.run_or_next``.
"""

from __future__ import annotations

import datetime as _dt
import unittest
from types import SimpleNamespace

from compass.overlay import run_or_next
from compass.screens.command import appointments

UTC = _dt.timezone.utc
#: Mount Balrior's Convergence as the schedule has it: from 00:00 UTC every 3 hours, 10 minutes a run.
CONVERGENCE = {"offset": "00:00", "repeat": "03:00", "duration": 10, "location": "Mount Balrior",
               "waypoint": "[&BK4OAAA=]", "category": "Janthir Wilds"}
#: A meta a plan row names by its whole name: every 2 hours from 00:00 UTC, 25 minutes a run.
AMNYTAS = {"offset": "00:00", "repeat": "02:00", "duration": 25, "location": "Amnytas",
           "waypoint": "[&BDQOAAA=]", "category": "Secrets of the Obscure"}
EVENTS = {"Convergence": CONVERGENCE, "Defense of Amnytas": AMNYTAS}


def at(hour: int, minute: int = 0) -> _dt.datetime:
    return _dt.datetime(2026, 9, 30, hour, minute, tzinfo=UTC)


def local(moment: _dt.datetime) -> str:
    return moment.astimezone().strftime("%H:%M")


def his_pin(now: _dt.datetime) -> dict:
    mine = SimpleNamespace(pins=[SimpleNamespace(id="1886e3f0ab36", what="Convergence", kind="event",
                                                 key="Convergence")])
    store = SimpleNamespace(active=[], projects=[])
    return appointments(store, {}, mine, EVENTS, now)["pinned"][0]


def a_named_row(now: _dt.datetime) -> dict:
    """A ready earn row whose words name the meta by its whole name (``compass.schedule.named_in``)."""
    from compass.projects.plan import Line

    project = SimpleNamespace(name="Obsidian Light Pants", priority="High")
    line = Line(state="READY", kind="earn", step="Pouch of Stardust", need=2, have=0,
                how="1 a day from the Defense of Amnytas meta chest")
    plan = SimpleNamespace(lines=[line])
    store = SimpleNamespace(active=[project], projects=[project])
    said = appointments(store, {project.name: plan}, SimpleNamespace(pins=[]), EVENTS, now)
    return next(row for row in said["needed"] if row["what"] == "Defense of Amnytas")


class APinnedEventIsOnNowWhileItRunsTests(unittest.TestCase):
    def test_before_during_and_after_the_run(self) -> None:
        self.assertEqual(f"next at {local(at(21))}, every 3 hours", his_pin(at(20, 55))["when"])
        self.assertEqual("on now, every 3 hours", his_pin(at(21, 0))["when"], "the run's first minute")
        self.assertEqual("on now, every 3 hours", his_pin(at(21, 5))["when"], "17:05 his time, in its run")
        self.assertEqual("on now, every 3 hours", his_pin(at(21, 9))["when"])
        self.assertEqual(f"next at {local(at(0) + _dt.timedelta(days=1))}, every 3 hours", his_pin(at(21, 10))["when"],
                         "the run's ten minutes are over")
        self.assertEqual(f"next at {local(at(0) + _dt.timedelta(days=1))}, every 3 hours", his_pin(at(21, 12))["when"])

    def test_on_now_exactly_when_the_shared_rule_says_a_run_is_on(self) -> None:
        moment = at(20, 50)
        while moment < at(21, 30):
            on = run_or_next(CONVERGENCE, moment)[1]
            self.assertEqual(on, his_pin(moment)["when"].startswith("on now"), moment)
            moment += _dt.timedelta(minutes=1)

    def test_the_rest_of_his_row_is_as_it_was(self) -> None:
        row = his_pin(at(21, 5))
        self.assertEqual(("Convergence", "event", "[&BK4OAAA=]", "Convergence"),
                         (row["what"], row["kind"], row["waypoint"], row["schedule"]))


class ARowThatNamesItsEventIsOnNowWhileItRunsTests(unittest.TestCase):
    def test_before_during_and_after_the_run(self) -> None:
        self.assertEqual(f"next at {local(at(20))}, every 2 hours", a_named_row(at(19, 58))["when"])
        self.assertEqual("on now, every 2 hours", a_named_row(at(20, 10))["when"])
        self.assertEqual("on now, every 2 hours", a_named_row(at(20, 24))["when"])
        self.assertEqual(f"next at {local(at(22))}, every 2 hours", a_named_row(at(20, 25))["when"])
        self.assertEqual("Obsidian Light Pants needs Pouch of Stardust", a_named_row(at(20, 10))["why"])


if __name__ == "__main__":
    unittest.main()
