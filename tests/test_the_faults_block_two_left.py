"""(Step 6, block 3, section 7) The seven faults block 2's verification found.

7.1 the first fill is waited for; 7.2 a file in use does not stop the copy; 7.3 a
viewer's read never makes the publisher's save fail; 7.4 a short account read never
replaces a whole one; 7.5 a viewer's Black Box rows come from the NAS; 7.6 only the
bundles that changed are published; 7.7 the window reports itself while it is open.
"""

from __future__ import annotations

import datetime as _dt
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from compass import local_copy, records
from compass.local_copy import CopyKeeper, LocalCopy

from gw2api.storage import replace_patiently

from tests.compass_support import temp_root
from tests.test_the_local_copy import ACopyFixture, EXPECTED, a_full_mirror, put, say_published, stamp, ALL_PARTS
from tests.test_the_viewer import Heard


class TheFirstFillIsWaitedFor(ACopyFixture):
    """7.1: nothing loads until the fill and the owner's files are both in."""

    def test_the_copy_is_not_ready_until_his_own_files_are_there(self) -> None:
        record = dict(local_copy.read_record(self.settings))
        self.assertFalse(local_copy.copy_ready(record), "nothing copied yet")
        self.refresh()
        record = local_copy.read_record(self.settings)
        self.assertTrue(local_copy.copy_ready(record))
        self.assertIn("owner", record["parts"], "his own files are part of being ready")
        without = {**record, "parts": {k: v for k, v in record["parts"].items() if k != "owner"}}
        self.assertFalse(local_copy.copy_ready(without), "a window would wait for them")

    def test_the_window_waits_for_them_before_it_loads(self) -> None:
        from compass.server import AppState

        state = AppState(self.settings)
        state._stop.set()                                  # the window closes while it waits
        self.assertFalse(state.wait_for_the_copy())
        self.assertIn("copying from the NAS", state.stage)


class AFileInUse(ACopyFixture):
    """7.2: a file a program here holds open is skipped and tried again."""

    def setUp(self) -> None:
        super().setUp()
        # A held file is tried again after a pause.  The pause is the product's
        # and its length proves nothing here, and waiting it out cost 9 s of every
        # run (block 12, section 1): the tries all still happen, every one of
        # them, and are counted.
        self.pauses: list = []
        pausing = mock.patch("gw2api.storage.time", SimpleNamespace(sleep=self.pauses.append))
        pausing.start()
        self.addCleanup(pausing.stop)
        self.refresh()
        time.sleep(0.02)
        put(self.mirror, "reference/mysticcrafting/data.db", "a newer database")
        put(self.mirror, "reference/api-items/items.jsonl", '{"id": 2}\n')
        put(self.mirror, "reference/manifest.json", json.dumps({"sources": {"api-items": {"status": "current"}}}))
        say_published(self.mirror, **{name: stamp(5) for name in ALL_PARTS})

    def test_everything_else_lands_and_the_file_is_tried_again(self) -> None:
        self.refresh()                                     # the database lands the first time
        time.sleep(0.02)
        put(self.mirror, "reference/mysticcrafting/data.db", "a newer one still")
        put(self.mirror, "reference/api-items/items.jsonl", '{"id": 3}\n')
        say_published(self.mirror, **{name: stamp(9) for name in ALL_PARTS})
        held = self.copy / "reference" / "mysticcrafting" / "data.db"
        with held.open("rb"):                              # as the window holds the database open
            said = self.refresh()
            self.assertTrue(said["landed"])
            self.assertEqual('{"id": 3}\n', (self.copy / "reference" / "api-items" / "items.jsonl").read_text(
                encoding="utf-8"), "every other file carried on")
            self.assertEqual("a newer database", held.read_text(encoding="utf-8"), "the one in use is left alone")
            record = local_copy.read_record(self.settings)
            self.assertEqual(["reference/mysticcrafting/data.db"], list(record["in_use"]))
            value, _, problem = local_copy.health_words(self.settings)
            self.assertRegex(value, r"^Local copy: 1 file in use, tried again at \d\d:\d\d$")
            self.assertFalse(problem, "not red on the first try")
            self.refresh()
            self.refresh()
            _, _, problem = local_copy.health_words(self.settings)
            self.assertTrue(problem, "red on the third try")
        self.refresh()
        self.assertEqual("a newer one still", held.read_text(encoding="utf-8"), "and it lands once it is free")
        self.assertEqual({}, local_copy.read_record(self.settings)["in_use"])
        self.assertTrue(self.pauses, "the held file was tried again, with the product's pause between")

    def test_the_manifest_waits_for_the_datasets_beside_it(self) -> None:
        held = self.copy / "reference" / "api-items" / "items.jsonl"
        before = (self.copy / "reference" / "manifest.json").read_text(encoding="utf-8")
        with held.open("rb"):
            self.refresh()
            self.assertEqual(before, (self.copy / "reference" / "manifest.json").read_text(encoding="utf-8"),
                             "the manifest never names a dataset the copy has not got")
        self.refresh()
        self.assertIn("api-items", (self.copy / "reference" / "manifest.json").read_text(encoding="utf-8"))


class AReadNeverStopsASave(unittest.TestCase):
    """7.3: a viewer reading the mirror must never make the publisher's rename fail."""

    @unittest.skipUnless(__import__("sys").platform == "win32",
                         "only Windows refuses a rename over an open file")
    def test_a_rename_over_a_file_this_program_is_reading_goes_through(self) -> None:
        from compass import shared

        folder = temp_root()
        path, newer = folder / "published.json", folder / "published.json.landing"
        path.write_text("the old one", encoding="utf-8")
        newer.write_text("the new one", encoding="utf-8")
        with open(path, "rb"):                             # as Python opens a file by itself
            with self.assertRaises(PermissionError):
                newer.replace(path)
        with shared.open_shared(path) as reading:           # as every read of the mirror does now
            self.assertEqual(b"the old one", reading.read())
            replace_patiently(newer, path)                  # ...and the publisher's save goes through
        self.assertEqual("the new one", path.read_text(encoding="utf-8"))

    @unittest.skipUnless(__import__("sys").platform == "win32",
                         "only Windows refuses a rename over an open file")
    def test_the_publisher_still_waits_for_a_reader_that_does_not_allow_it(self) -> None:
        folder = temp_root()
        path, newer = folder / "published.json", folder / "published.json.landing"
        path.write_text("the old one", encoding="utf-8")
        newer.write_text("the new one", encoding="utf-8")
        heard = Heard()
        with open(path, "rb"), self.assertRaises(PermissionError):
            replace_patiently(newer, path, tries=2, seconds=0.1, log=heard)
        self.assertTrue(any("save retried" in line for line in heard.lines), heard.lines)

    def test_the_copy_reads_the_mirror_that_way(self) -> None:
        from compass import local_copy, shared

        opened: list[str] = []
        real = shared.open_shared
        with mock.patch.object(shared, "open_shared", side_effect=lambda p: opened.append(str(p)) or real(p)):
            fixture = ACopyFixture("run")
            fixture.setUp()
            try:
                fixture.refresh()
            finally:
                fixture.tearDown()
        self.assertTrue(any("published.json" in name for name in opened), opened[:5])
        self.assertTrue(len(opened) > 10, f"every file it copied: {len(opened)}")


class AShortAccountRead(unittest.TestCase):
    """7.4: on 17 September at 02:01 the API answered 19 of 27 characters, and every
    screen counted 19 for ten minutes."""

    def snapshot(self, folder: Path, name: str, rows: list[dict], *, started: str) -> None:
        import gzip

        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        from compass.archive import HEADER_KEY, TRAILER_KEY

        lines = [json.dumps({HEADER_KEY: {"kind": folder.name, "started_at": started}})]
        lines += [json.dumps(row) for row in rows]
        lines.append(json.dumps({TRAILER_KEY: {"problems": [], "records": len(rows), "complete": True}}))
        with gzip.open(path, "wt", encoding="utf-8") as out:
            out.write("\n".join(lines) + "\n")

    def archive(self) -> Path:
        root = temp_root() / "archive" / "market"
        whole = [{"kind": "area", "area": "characters", "observed": True},
                 {"kind": "area", "area": "character:Babyrasta", "observed": True},
                 {"kind": "area", "area": "character:Esclavomula", "observed": True},
                 {"kind": "holding", "item_id": 19721, "count": 100, "location": "character",
                  "character": "Babyrasta"},
                 {"kind": "holding", "item_id": 19721, "count": 5, "location": "character",
                  "character": "Esclavomula"}]
        short = [{"kind": "area", "area": "characters", "observed": True},
                 {"kind": "area", "area": "character:Babyrasta", "observed": False,
                  "error": "did not come back"},
                 {"kind": "area", "area": "character:Esclavomula", "observed": True},
                 {"kind": "holding", "item_id": 19721, "count": 5, "location": "character",
                  "character": "Esclavomula"}]
        self.snapshot(root / "holdings" / "2026-09-17", "010000-whole.jsonl.gz", whole,
                      started="2026-09-17T01:00:00+00:00")
        self.snapshot(root / "holdings" / "2026-09-17", "020100-short.jsonl.gz", short,
                      started="2026-09-17T02:01:00+00:00")
        account_whole = [{"kind": "character", "name": "Babyrasta", "level": 80, "profession": "Warrior",
                          "crafting": [{"discipline": "Weaponsmith", "rating": 500, "active": True}]},
                         {"kind": "character", "name": "Esclavomula", "level": 80, "profession": "Warrior",
                          "crafting": []}]
        account_short = [{"kind": "area", "area": "character:Babyrasta", "observed": False,
                          "error": "did not come back"},
                         {"kind": "character", "name": "Esclavomula", "level": 80, "profession": "Warrior",
                          "crafting": []}]
        self.snapshot(root / "account" / "2026-09-17", "010000-whole.jsonl.gz", account_whole,
                      started="2026-09-17T01:00:00+00:00")
        self.snapshot(root / "account" / "2026-09-17", "020100-short.jsonl.gz", account_short,
                      started="2026-09-17T02:01:00+00:00")
        return root.parent

    def test_the_characters_that_did_not_come_back_are_carried_and_said(self) -> None:
        from compass.account import AccountState

        state = AccountState.load(self.archive())
        self.assertEqual(["Babyrasta", "Esclavomula"], sorted(c.name for c in state.characters))
        self.assertEqual(105, state.owned(19721), "what the carried character holds still counts")
        self.assertEqual(100, state.holdings[19721].by_location["Babyrasta"])
        self.assertEqual(["Babyrasta"], sorted(state.not_reread))
        short = _dt.datetime.fromisoformat("2026-09-17T02:01:00+00:00").astimezone()
        self.assertEqual(f"1 character not re-read since {short:%H:%M}", state.not_reread_words())
        self.assertEqual({"Weaponsmith": 500},
                         next(c for c in state.characters if c.name == "Babyrasta").crafting,
                         "and its crafting, which a plan needs")

    def test_the_health_window_says_it_on_the_account_line(self) -> None:
        from compass import health

        jobs = {"holdings": {"last": {"finished_at": "2026-09-17T02:01:00+00:00",
                                      "problems": ["character Babyrasta: did not come back",
                                                   "character Roba Vieja: did not come back"]}}}
        short = _dt.datetime.fromisoformat("2026-09-17T02:01:00+00:00").astimezone()
        self.assertEqual(f"2 characters not re-read since {short:%H:%M}", health._characters_not_reread(jobs))
        self.assertEqual("", health._characters_not_reread({"holdings": {"last": {"problems": []}}}))


class TheBlackBoxRowsOnAViewer(ACopyFixture):
    """7.5: on CHINO-DESKTOP the Combined row said "there is no scheduled task called
    'GW2 Black Box - combine every PC' on this computer", and the header said 1 problem."""

    def test_they_come_from_the_nas_and_never_from_a_task_here(self) -> None:
        from compass import health

        combined = Path(self.settings.drops.archive_path)
        combined.parent.mkdir(parents=True, exist_ok=True)
        combined.write_text("a drop archive", encoding="utf-8")
        when = _dt.datetime(2026, 9, 17, 16, 40, tzinfo=_dt.timezone.utc).astimezone()
        import os as _os

        _os.utime(combined, (when.timestamp(), when.timestamp()))
        backups = {"DEDICATED-PC": when - _dt.timedelta(minutes=30)}
        with mock.patch.object(health, "task_info", side_effect=AssertionError("no task is ever asked here")):
            backup, combine = health._black_box_tasks(self.settings, when + _dt.timedelta(minutes=5), backups)
        self.assertTrue(backup["from_the_nas"])
        self.assertFalse(backup["failed"])
        self.assertEqual(when, _dt.datetime.fromisoformat(combine["last_run"]),
                         "the combined archive's own time")
        self.assertEqual(40, _dt.datetime.fromisoformat(combine["next_run"]).minute)
        self.assertEqual(10, _dt.datetime.fromisoformat(backup["next_run"]).minute)
        row = health._combine_row(when + _dt.timedelta(minutes=5), combine)
        self.assertFalse(row.problem, row.saying)
        self.assertNotIn("no scheduled task", row.saying)

    def test_dedicated_pc_still_asks_its_own_task_scheduler(self) -> None:
        from compass import health

        from tests.compass_support import make_settings

        producer = make_settings(self.base / "dedicated-pc")
        with mock.patch.object(health, "task_info", return_value={"last_run": None}) as asked:
            health._black_box_tasks(producer, _dt.datetime.now(tz=_dt.timezone.utc), {})
        self.assertEqual(2, asked.call_count)


class OnlyTheBundlesThatChanged(unittest.TestCase):
    """7.6: nearly all 256 bundles were published every ten minutes, 51 MB per viewer."""

    def pages(self, root: Path, ids: dict[int, str]) -> None:
        for item_id, text in ids.items():
            path = root / "items" / f"{item_id}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"item_id": item_id, "data": {"note": text}}), encoding="utf-8")

    def test_a_bundle_whose_pages_did_not_change_is_not_rewritten(self) -> None:
        from compass.gw2app_packs import pack_path, write_pack

        root = temp_root() / "gw2app"
        self.pages(root, {1: "one", 257: "two"})
        write_pack(root, 1, {1, 257})
        made = pack_path(root, 1)
        first, stamp = made.read_bytes(), made.stat().st_mtime_ns
        time.sleep(0.02)
        write_pack(root, 1, {1, 257})
        self.assertEqual(first, made.read_bytes(), "byte for byte the same")
        self.assertEqual(stamp, made.stat().st_mtime_ns, "and not rewritten, so it is not published again")
        self.pages(root, {1: "one changed"})
        write_pack(root, 1, {1, 257})
        self.assertNotEqual(first, made.read_bytes(), "a changed page does rewrite it")


class TheWindowReportsItself(ACopyFixture):
    """7.7: DEDICATED-PC said "CHINO-DESKTOP window: not heard from since 14:10" while
    the window was open there, because the peer file was only written when its own
    health page was read."""

    def test_the_copy_s_refresh_writes_the_peer_file_every_minute(self) -> None:
        from compass import health, records
        from gw2api.storage import write_json_atomically

        beat = Path(self.settings.storage.state_directory) / "window" / health.WINDOW_BEAT
        beat.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomically(beat, {"written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
                                     "machine": records.machine_now()})
        health._PEER_WRITTEN.clear()
        self.refresh()
        path = self.mirror / "peers" / records.machine_now() / "health.json"
        # The copy writes the peer file beside the page, on a thread of its own,
        # so it is waited for.  This test used to read it at once and pass only
        # because each refresh spent seconds in false "in use" retries (block 12,
        # section 1): the thread had always finished by then.
        said = written(path)
        self.assertTrue(said["window_open"], said)
        self.assertEqual(records.machine_now(), said["machine"])
        self.assertIn("its window: open", said["window_words"])
        # ...and once a minute, not on every pass: a write wrongly started would
        # land inside the half second it is given.
        first = said["written_at"]
        self.refresh()
        time.sleep(0.5)
        from compass import shared

        self.assertEqual(first, shared.read_json(path)["written_at"])
        health._PEER_WRITTEN.clear()
        self.refresh()
        self.assertNotEqual(first, written(path, not_at=first)["written_at"])


def written(path: Path, *, not_at: str = "", seconds: float = 10.0) -> dict:
    """The peer file once it has been written (again, when ``not_at`` names the last time)."""
    from compass import shared

    until = time.monotonic() + seconds
    said: dict = {}
    while time.monotonic() < until:
        try:
            said = shared.read_json(path)
        except (OSError, ValueError):
            said = {}
        if said and said.get("written_at") != not_at:
            return said
        time.sleep(0.05)
    return said


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
