"""The drop record - the one new record kind of block 17 (section 5).

A fixture stream goes through section 4's client, from the suite's own scratch
websocket server on 127.0.0.1 (never DRF): a container opened with sixteen
things in one second, two identical drops in one second, a coin going down, a
kill, a trading-post sale's coin, a fractal, and - on a second connection after
the first was closed - a repeat.  Then the fold of two hearings, the position
from a packet 0.4 s and 3 s old, and `check`'s contract on the scratch state.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass import drf, droprecord, records
from compass.contracts import check as check_contract, load_contracts
from compass.contracts.measure import measure
from compass.maps.position import Position
from tests.compass_support import make_settings, temp_root
from tests.test_compass_listens_to_drf import TOKEN, ScratchDrf, StopAfter
from tests.test_the_two_pcs_merge import TwoPCs

UTC = _dt.timezone.utc
BOX = 88145                     # a container that went down by one


def message(stamp: str, items: dict, curr: dict | None = None, character: str = "Babyrasta", mf: int = 312) -> bytes:
    body = {"kind": "data", "payload": {"character": character,
                                        "drop": {"items": {str(k): v for k, v in items.items()},
                                                 "curr": {str(k): v for k, v in (curr or {}).items()},
                                                 "mf": mf, "timestamp": stamp}}}
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


SIXTEEN = message("2026-09-23T23:50:01.1000001Z", {BOX: -1, **{70000 + n: 1 for n in range(15)}}, {1: 125})
TWIN = message("2026-09-23T23:50:02.2000002Z", {19721: 3})
COIN_DOWN = message("2026-09-23T23:50:03.3000003Z", {44432: -1}, {1: -40})
KILL = message("2026-09-23T23:50:04.4000004Z", {24277: 2})
SALE = message("2026-09-23T23:50:05.5000005Z", {}, {1: 12345})
FRACTAL = message("2026-09-23T23:50:06.6000006Z", {49424: 1})


class AStream:
    """Two connections: the first plays the evening and is closed by the source,
    the second opens with a repeat of the first connection's twin."""

    def __init__(self, where=None) -> None:  # noqa: ANN001
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.server = ScratchDrf([[("text", SIXTEEN), ("text", TWIN), ("text", TWIN), ("text", COIN_DOWN),
                                   ("text", KILL), ("text", SALE), ("text", FRACTAL), ("close",)],
                                  [("text", TWIN), ("close",)]])
        self.server.start()
        self.builder = droprecord.Builder(machine="Chino-Desktop", where=where,
                                          map_name=droprecord.map_namer(None))
        self.writer = droprecord.Writer(self.settings, machine="CHINO-DESKTOP")
        self.sleep = StopAfter(2)
        self.listener = drf.Listener(state_dir=self.settings.storage.state_directory, machine="CHINO-DESKTOP",
                                     token=lambda: TOKEN, url=self.server.url, sleep=self.sleep,
                                     on_frame=self.heard)
        self.sleep.listener = self.listener

    def heard(self, payload: bytes, hearing: drf.Hearing) -> None:
        parsed = drf.parse(payload)
        line = self.builder.build(parsed, hearing) if parsed is not None else None
        if line is not None:
            self.builder.when_whole(line, self.writer.put)

    def run(self) -> list[dict]:
        self.listener.run()
        self.server.done.wait(10)
        self.writer.stop()
        return droprecord.read_lines(self.settings.storage.state_directory)


class TheStreamBecomesTheRecordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        def where(character, at):  # noqa: ANN001, ANN202 - the game's own reading, this second
            return droprecord.Reading(map_id=955, x=1.0, y=2.0, z=3.0, at=at, from_the_game=True) \
                if character == "Babyrasta" else None
        cls.stream = AStream(where)
        cls.lines = cls.stream.run()

    def by_stamp(self, stamp: str) -> list[dict]:
        return [line for line in self.lines if line["at"].startswith(stamp)]

    def test_one_line_per_message_and_every_field_on_every_line(self) -> None:
        self.assertEqual(8, len(self.lines), "seven on the first connection, one on the second")
        for line in self.lines:
            self.assertEqual(set(droprecord.FIELDS) | {"id", "changed_at", "changed_on"}, set(line))
            self.assertEqual(["CHINO-DESKTOP"], line["seen_by"])

    def test_the_container_is_named_on_the_sixteen_things_that_came_out_of_it(self) -> None:
        line = self.by_stamp("2026-09-23T23:50:01")[0]
        self.assertEqual(BOX, line["container"])
        events = droprecord.events_of(line)
        self.assertEqual(17, len(events), "sixteen things up (fifteen items and coin) and the box down")
        self.assertEqual(16, sum(1 for e in events if e["container"] == BOX))
        self.assertEqual("2026-09-23T23:50:01.1000001+00:00", line["at"], "DRF's time to the seventh digit")

    def test_two_identical_drops_in_one_second_are_two_lines_neither_marked(self) -> None:
        first = [line for line in self.by_stamp("2026-09-23T23:50:02") if not line["possibly_repeated"]]
        self.assertEqual(2, len(first))
        self.assertEqual(1, len({line["drop_key"] for line in first}))
        self.assertEqual(2, len({line["key"] for line in first}), "two hearings, two keys")

    def test_a_repeat_after_the_reconnect_is_marked_possibly_repeated(self) -> None:
        marked = [line for line in self.lines if line["possibly_repeated"]]
        self.assertEqual(1, len(marked))
        self.assertTrue(marked[0]["at"].startswith("2026-09-23T23:50:02"))
        self.assertNotEqual(marked[0]["key"].split(":")[1], self.lines[0]["key"].split(":")[1],
                            "a connection of its own")

    def test_a_coin_going_down_and_a_kill_name_no_container(self) -> None:
        self.assertIsNone(self.by_stamp("2026-09-23T23:50:03")[0]["container"])
        self.assertIsNone(self.by_stamp("2026-09-23T23:50:04")[0]["container"])

    def test_a_sales_coin_is_explained_only_by_the_matching_trade(self) -> None:
        sale = self.by_stamp("2026-09-23T23:50:05")[0]
        one = {"coins": 12345, "at": "2026-09-23T23:48:00+00:00", "item_id": 19721}
        other = {"coins": 12345, "at": "2026-09-23T23:52:00+00:00", "item_id": 24277}
        self.assertEqual(one, droprecord.explain_coin(sale, [one]))
        self.assertIsNone(droprecord.explain_coin(sale, [one, other]), "two candidates: neither is claimed")
        self.assertIsNone(droprecord.explain_coin(sale, [{"coins": 12000, "at": one["at"]}]),
                          "never arithmetic: a different amount explains nothing")

    def test_a_fractal_is_named_by_its_own_name(self) -> None:
        line = self.by_stamp("2026-09-23T23:50:06")[0]
        self.assertEqual((955, "Molten Furnace Fractal", droprecord.FROM_THE_GAME),
                         (line["map_id"], line["map_name"], line["where_from"]))
        self.assertEqual(25, len([k for k in droprecord.fractal_names() if k != 872]), "the 25, one by one")

    def test_the_magic_find_is_kept_on_every_line(self) -> None:
        self.assertEqual({312}, {line["magic_find"] for line in self.lines})


class TheFoldTests(unittest.TestCase):
    def test_two_hearings_of_one_message_are_one_drop_seen_by_both_with_the_windows_map(self) -> None:
        common = {"kind": "drop", "drop_key": "Babyrasta|2026-09-23T23:50:02.2000002+00:00|i:19721:3",
                  "at": "2026-09-23T23:50:02.2000002+00:00", "character": "Babyrasta", "magic_find": 312,
                  "items": [[19721, 3]], "currencies": [], "container": None, "possibly_repeated": False}
        window = dict(common, key="drflive:a:1", map_id=1206, map_name="Mistlock Sanctuary",
                      position={"x": 1, "y": 2, "z": 3}, where_from=droprecord.FROM_THE_GAME,
                      seen_by=["CHINO-DESKTOP"], machine="CHINO-DESKTOP", heard_at="2026-09-23T23:50:02.30+00:00")
        recorder = dict(common, key="drflive:b:1", map_id=None, map_name=None, position=None, where_from=None,
                        seen_by=["DEDICATED-PC"], machine="DEDICATED-PC", heard_at="2026-09-23T23:50:02.25+00:00")
        second = dict(recorder, key="drflive:b:2", heard_at="2026-09-23T23:50:02.26+00:00")
        drops = droprecord.fold([recorder, window, second])
        self.assertEqual(2, len(drops), "the second identical drop the recorder heard stays a drop of its own")
        both = [d for d in drops if len(d["seen_by"]) == 2][0]
        self.assertEqual(["CHINO-DESKTOP", "DEDICATED-PC"], both["seen_by"])
        self.assertEqual((1206, "Mistlock Sanctuary", droprecord.FROM_THE_GAME),
                         (both["map_id"], both["map_name"], both["where_from"]))
        self.assertEqual(sorted(["drflive:a:1", "drflive:b:1"]), sorted(both["keys"]))


class ThePositionOnDedicatedPcTests(unittest.TestCase):
    def ear(self, age: float, heard: _dt.datetime) -> SimpleNamespace:
        position = Position(machine="CHINO-DESKTOP", character="Babyrasta", map_id=1206, x=10.0, y=1.0, z=-5.0,
                            facing=None, at="", arrived_at="")
        arrived = heard - _dt.timedelta(seconds=age)
        return SimpleNamespace(latest_of=lambda character: (position, arrived) if character == "Babyrasta" else None)

    def test_a_packet_0_4_seconds_old_gives_the_map_and_one_3_seconds_old_waits_for_the_next(self) -> None:
        """The one rule (block 26, section 5): a packet within READING_SECONDS places the
        drop at once; one 3 s old leaves it in a hole, waiting for the packet after it."""
        from compass.market import MarketRecorder

        heard = _dt.datetime(2026, 9, 23, 23, 50, 2, tzinfo=UTC)
        fresh = SimpleNamespace(compass_positions=self.ear(0.4, heard), positions=None)
        said = droprecord.place(MarketRecorder._drop_where(fresh, "Babyrasta", heard), None, heard)
        self.assertEqual((1206, "a position packet 0.4 s old from CHINO-DESKTOP"), (said.map_id, said.said))
        stale = SimpleNamespace(compass_positions=self.ear(3.0, heard), positions=None)
        self.assertEqual(droprecord.WAIT,
                         droprecord.place(MarketRecorder._drop_where(stale, "Babyrasta", heard), None, heard))

    def test_a_drop_with_no_position_carries_the_not_known_value(self) -> None:
        builder = droprecord.Builder(machine="DEDICATED-PC")
        line = builder.build(drf.parse(TWIN), drf.Hearing(machine="DEDICATED-PC", connection="c", ordinal=1,
                                                          arrived_at=_dt.datetime(2026, 9, 23, tzinfo=UTC)))
        self.assertEqual((None, None, None, None),
                         (line["map_id"], line["map_name"], line["position"], line["where_from"]))


class TheWindowsLinesTravelTests(TwoPCs):
    def test_journalled_on_the_playing_pc_and_merged_on_dedicated_pc(self) -> None:
        builder = droprecord.Builder(machine="CHINO-DESKTOP")
        line = builder.build(drf.parse(KILL), drf.Hearing(machine="CHINO-DESKTOP", connection="w", ordinal=1,
                                                          arrived_at=_dt.datetime(2026, 9, 23, 23, 50, 4,
                                                                                  tzinfo=UTC)))
        with self.as_b():
            writer = droprecord.Writer(self.settings, machine="CHINO-DESKTOP")
            writer.put(line)
            writer.stop()
        self.refresh_b(minutes=2)
        said = self.merge_on_a(minutes=2)
        theirs = droprecord.read_lines(self.a_state)
        self.assertEqual([line["key"]], [row["key"] for row in theirs])
        self.assertEqual(1, said["machines"]["CHINO-DESKTOP"]["applied"])


class TheContractTests(unittest.TestCase):
    def test_check_s_contract_passes_and_the_lines_are_counted_as_events(self) -> None:
        stream = AStream()
        stream.run()
        state = stream.settings.storage.state_directory
        contract = load_contracts()["drops-record"]
        counts = measure(contract, rows={}, state_dir=state)
        self.assertEqual(8, counts["lines"])
        self.assertEqual(17 + 2 + 2 + 1 + 1 + 1 + 1, counts["events"],
                         "the box and its 16, two twins, the blueprint and its fee, a kill, a sale, a fractal, a repeat")
        self.assertTrue(check_contract(contract, counts).ok)

    def test_a_line_with_a_container_on_coin_going_down_fails_it(self) -> None:
        state = temp_root() / "state"
        path = droprecord.record_path(state)
        path.parent.mkdir(parents=True)
        bad = {name: None for name in droprecord.FIELDS}
        bad.update(kind="drop", id="x1", key="k", items=[[44432, -1]], currencies=[[1, -40]], container=44432)
        path.write_text(json.dumps(bad) + "\n" + json.dumps(dict(bad)) + "\n", encoding="utf-8")
        counts = droprecord.measure(state)
        self.assertEqual((0, 0), (counts["no container on a coin going down"], counts["no line edited"]))
        self.assertFalse(check_contract(load_contracts()["drops-record"], counts).ok)

    def test_the_kind_is_known_to_the_records_and_appends_without_reading_it_all(self) -> None:
        self.assertIn("drops", records.KINDS)
        self.assertTrue(records.KINDS["drops"].fast and records.KINDS["drops"].jsonl)
        self.assertEqual(("drops", "drops.jsonl"), records.KINDS["drops"].parts)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
