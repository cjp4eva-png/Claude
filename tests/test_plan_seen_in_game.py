"""A drop on a plan line.

The feed sees a thing arrive seconds after it drops; the account's own read
catches up minutes later.  The line says both, in that order - and the have
column never moves on the feed alone, because the API is what says what he
holds.
"""

from __future__ import annotations

import datetime as _dt
import unittest

from compass.account import AccountState, AreaStatus
from compass.blackbox import Event
from compass.drops import Holdings, Seen, Verdict, seen_lately
from compass.graph import Graph
from compass.projects import PlanBuilder, Project
from compass.blackbox import KIND_DROP, KIND_MOVE

from tests.compass_support import temp_root
from tests.test_projects_plan import build_world

AT = "2026-09-14T06:00:00+00:00"


def an_event(**kw) -> Event:
    base = dict(id=1, dedup_key="k", occurred_at=AT, character="Babyrasta",
                entity_kind="item", entity_id=3, quantity=1, name="Beryl Crystal")
    base.update(kw)
    return Event(**base)


class WhatTheLineSaysTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.ref, self.market = build_world(self.root)
        account = AccountState()
        account.areas["holdings"] = AreaStatus("holdings", True)
        account.holdings_loaded = True
        self.graph = Graph(self.ref, self.market, account)

    def plan(self, seen):
        return PlanBuilder(graph=self.graph, seen=seen).build(
            Project(name="Beryl Orb", item_id=2, quantity=4))

    def line_for(self, plan, step="Beryl Crystal"):
        return next(l for l in plan.lines if l.step == step)

    def test_a_line_with_nothing_seen_says_nothing(self) -> None:
        self.assertEqual("", self.line_for(self.plan({})).seen_in_game)

    def test_the_feed_seeing_it_puts_the_time_on_the_line(self) -> None:
        seen = {3: Seen(item_id=3, at="02:00", quantity=1, confirmed=False)}
        self.assertEqual("seen in game 02:00", self.line_for(self.plan(seen)).seen_in_game)

    def test_the_read_that_agrees_is_said_beside_it(self) -> None:
        seen = {3: Seen(item_id=3, at="02:00", confirmed=True, confirmed_at="02:10")}
        self.assertEqual("seen in game 02:00 · confirmed by the API 02:10",
                         self.line_for(self.plan(seen)).seen_in_game)

    def test_a_drop_the_reads_never_saw_says_so(self) -> None:
        seen = {3: Seen(item_id=3, at="02:00", confirmed=False,
                        waiting="seen in game 02:00, not in the API's reads")}
        said = self.line_for(self.plan(seen)).seen_in_game
        self.assertEqual("seen in game 02:00, not in the API's reads", said)

    def test_the_have_column_never_moves_on_a_drop(self) -> None:
        """The API stays the truth.  Whatever the feed says, what he holds is
        what the account's own read said he holds."""
        before = self.line_for(self.plan({}))
        after = self.line_for(self.plan({3: Seen(item_id=3, at="02:00", quantity=99,
                                                 confirmed=True, confirmed_at="02:10")}))
        self.assertEqual(before.have, after.have)
        self.assertEqual(before.need, after.need)
        self.assertEqual(before.get, after.get)

    def test_it_is_on_the_printed_plan_too(self) -> None:
        seen = {3: Seen(item_id=3, at="02:00", confirmed=True, confirmed_at="02:10")}
        cells = self.line_for(self.plan(seen)).cells()
        self.assertIn("seen in game 02:00", cells["how"])


class WhatTheFeedOffersTests(unittest.TestCase):
    def test_only_drops_reach_a_plan_line(self) -> None:
        """A thing sold, spent or moved is not news a plan line wants."""
        drop = (an_event(id=1), Verdict(KIND_DROP, confirmed=True))
        moved = (an_event(id=2, entity_id=9, name="Queen Bee Infusion", classed="move"),
                 Verdict(KIND_MOVE, confirmed=False))
        found = seen_lately([drop, moved])
        self.assertEqual([3], sorted(found))

    def test_the_newest_sighting_of_a_thing_is_the_one_kept(self) -> None:
        older = an_event(id=1, occurred_at="2026-09-14T05:00:00+00:00")
        newer = an_event(id=2, occurred_at="2026-09-14T06:00:00+00:00")
        # The feed arrives newest first, as the archive returns it.
        found = seen_lately([(newer, Verdict(KIND_DROP, confirmed=True)),
                             (older, Verdict(KIND_DROP, confirmed=True))])
        self.assertEqual(newer.local_time(), found[3].at)

    def test_the_confirming_read_is_the_first_one_after_it(self) -> None:
        holdings = Holdings(times=[
            _dt.datetime(2026, 9, 14, 5, 50, tzinfo=_dt.timezone.utc),
            _dt.datetime(2026, 9, 14, 6, 10, tzinfo=_dt.timezone.utc),
            _dt.datetime(2026, 9, 14, 6, 20, tzinfo=_dt.timezone.utc)])
        found = seen_lately([(an_event(), Verdict(KIND_DROP, confirmed=True))], holdings)
        when = _dt.datetime(2026, 9, 14, 6, 10, tzinfo=_dt.timezone.utc).astimezone()
        self.assertEqual(f"{when:%H:%M}", found[3].confirmed_at)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
