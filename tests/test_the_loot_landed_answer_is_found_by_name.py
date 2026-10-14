"""The parked spots' "loot landed today" is found by the reads' names and worked out once a screen (block 56, section 1;
the block-55 check's Finding 8; his 413).

At cf0ec99 every Command Center reload with one spot parked took 45.4 to 46.9 s: landed_today opened every holdings
read since 10 Sep until it reached his day - 4,181 of 4,322 reads, 22.2 s - and the screen asked it twice per parked
spot.  Now the first read of his local day is found by the reads' names (<UTC day>/<HHMMSS>-<run>), every older read is
skipped unopened, and the screen asks once for every parked spot together.  The answer is the one it gave before.

Since block 57 (section 3) the day is the game's - from the daily reset, 00:00 UTC - not his PC's midnight, so MIDNIGHT
here is that reset (tests/test_the_parked_chip_counts_the_games_day.py has the rest).
"""

from __future__ import annotations

import datetime as _dt
import unittest
from unittest import mock

from compass import account
from compass.account import landed_today, landed_today_for
from compass.command import Mine
from compass.projects import ProjectStore
from compass.screens import command

from tests.compass_support import temp_root
from tests.every_pc_support import a_snapshot
from tests.test_parking_spots import CHEST, SPOTS, VEIN

UTC = _dt.timezone.utc
DAY = _dt.date(2026, 10, 11)
#: The daily reset that began the game's DAY (block 57, section 3: the game's day, no longer his PC's midnight).
MIDNIGHT = _dt.datetime.combine(DAY, _dt.time(), tzinfo=UTC)
ORE, ORB, SHARD = 19701, 24507, 88045


def bags(**held: int) -> list[dict]:
    ids = {"ore": ORE, "orb": ORB, "shard": SHARD}
    return [{"item_id": ids[name], "count": count, "location": "character", "character": "Babyrasta"}
            for name, count in held.items()]


class FoundByNameTests(unittest.TestCase):
    def setUp(self) -> None:
        self.archive = temp_root() / "archive"
        self.folder = self.archive / "market" / "holdings"

    def read(self, at: _dt.datetime, rows: list[dict], name: str = "rec") -> None:
        a_snapshot(self.folder, at, rows, name=name)

    def a_month(self) -> None:
        """Thirty days before his day, a read every six hours; his day: the ore up, the orb the same."""
        for n in range(30 * 4):
            self.read(MIDNIGHT - _dt.timedelta(hours=6 * (n + 1)), bags(ore=1, orb=2, shard=3), name=f"old{n:03d}")
        self.read(MIDNIGHT + _dt.timedelta(minutes=10), bags(ore=1, orb=2, shard=3), name="first")
        self.read(MIDNIGHT + _dt.timedelta(hours=9), bags(ore=4, orb=2, shard=3), name="noon")

    def opened(self, call):  # noqa: ANN001, ANN201
        seen: list = []
        real = account.iter_snapshot

        def counting(path, *a, **kw):  # noqa: ANN001, ANN002, ANN003
            seen.append(path.name)
            return real(path, *a, **kw)

        with mock.patch.object(account, "iter_snapshot", counting):
            return call(), seen

    def test_only_the_reads_his_day_needs_are_opened(self) -> None:
        self.a_month()
        now = MIDNIGHT + _dt.timedelta(hours=12)
        said, seen = self.opened(lambda: landed_today(self.archive, [ORE], now))
        self.assertTrue(said)
        self.assertLessEqual(len(seen), 3, seen)
        self.assertNotIn("old100-", " ".join(seen))
        self.assertEqual({"old000", "first", "noon"}, {name.split("-", 1)[1].split(".")[0] for name in seen},
                         "the newest read before the day, the day's first, the newest")

    def test_the_answer_is_the_same_as_reading_every_file(self) -> None:
        self.a_month()
        now = MIDNIGHT + _dt.timedelta(hours=12)
        self.assertTrue(landed_today(self.archive, [ORE], now))
        self.assertFalse(landed_today(self.archive, [ORB], now))
        self.assertFalse(landed_today(self.archive, [ORB, SHARD], now))
        self.assertTrue(landed_today(self.archive, [ORB, ORE], now))
        self.assertIsNone(landed_today(self.archive, [], now))

    def test_many_spots_at_once_open_the_same_few_reads_and_answer_each(self) -> None:
        self.a_month()
        now = MIDNIGHT + _dt.timedelta(hours=12)
        said, seen = self.opened(lambda: landed_today_for(self.archive, {"vein": [ORE, ORB], "chest": [SHARD],
                                                                          "nothing": []}, now))
        self.assertEqual({"vein": True, "chest": False, "nothing": None}, said)
        self.assertLessEqual(len(seen), 3, seen)

    def test_no_read_yet_today_is_cannot_say(self) -> None:
        for n in range(8):
            self.read(MIDNIGHT - _dt.timedelta(hours=3 * (n + 1)), bags(ore=1), name=f"old{n}")
        self.assertIsNone(landed_today(self.archive, [ORE], MIDNIGHT + _dt.timedelta(minutes=5)))

    def test_a_read_named_just_before_midnight_whose_start_is_after_it_is_the_first(self) -> None:
        """A read's name is the second it began; its started_at a moment later.  Named 23:59:59, started 00:00:00.4:
        it is his day's first read, as it always was."""
        self.read(MIDNIGHT - _dt.timedelta(hours=6), bags(ore=1), name="older")
        early = MIDNIGHT - _dt.timedelta(seconds=1)
        path = a_snapshot(self.folder, early, bags(ore=2), name="edge")
        text = path.read_bytes()
        import gzip
        import json

        with gzip.open(path, "rt", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        header = json.loads(lines[0])
        header["_compass"]["started_at"] = (MIDNIGHT + _dt.timedelta(milliseconds=400)).isoformat()
        lines[0] = json.dumps(header)
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        self.assertNotEqual(text, path.read_bytes())
        self.read(MIDNIGHT + _dt.timedelta(hours=2), bags(ore=3), name="later")
        self.assertTrue(landed_today(self.archive, [ORE], MIDNIGHT + _dt.timedelta(hours=3)),
                        "2 -> 3: the 23:59:59 read is the day's first; taking the 02:00 one would compare it with itself")


class OncePerScreenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.mine = Mine(path=Mine.file(self.root / "state"))
        self.mine.add(VEIN.what, kind=command.PARKING_KIND, cadence="daily")
        self.mine.add(CHEST.what, kind=command.PARKING_KIND, cadence="daily")

    def test_the_screen_asks_once_for_every_parked_spot(self) -> None:
        asked: list = []

        def answer(archive, wanted, now=None):  # noqa: ANN001, ANN202
            asked.append(sorted(wanted))
            return {VEIN.what: True, CHEST.what: None}

        now = _dt.datetime(2026, 10, 11, 16, 0, tzinfo=UTC)
        with mock.patch.object(account, "landed_today_for", answer):
            built = command.build(ProjectStore([]), {}, mine=self.mine, spots=SPOTS, archive=self.root / "archive",
                                  now=now)
        self.assertEqual([[CHEST.what, VEIN.what]], asked, "one ask, both spots")
        yours = {row["name"]: row for row in built["checklist"]["yours"]}
        self.assertEqual(command.LOOT_LANDED, yours[VEIN.what]["state"])
        self.assertEqual(command.BAGS_CANNOT_SAY, yours[CHEST.what]["state"])
        line = next(a for a in built["do_next"]["actions"] if a["step"] == command.LOOT_YOUR_SPOTS)
        self.assertEqual("1 of 2 today", line["marked"])

    def test_without_an_archive_nothing_is_asked(self) -> None:
        with mock.patch.object(account, "landed_today_for", side_effect=AssertionError("asked")):
            built = command.build(ProjectStore([]), {}, mine=self.mine, spots=SPOTS, archive=None)
        self.assertEqual({command.BAGS_CANNOT_SAY}, {row["state"] for row in built["checklist"]["yours"]})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
