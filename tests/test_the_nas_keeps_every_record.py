"""The NAS is the permanent record: the keeper (block 34, section 12; THE list item 184; his words of 29
September: "The NAS is the permanent record not the dedicated pc").

The records Compass cannot make again lived in one copy, on DEDICATED-PC; the mirror on the NAS is a rolling
window each part prunes.  The keeper, a part of the recorder's publish on its own lane, writes every file of
those kinds to the NAS archive under the same names: copied when new or changed, landed whole, verified by
size and sha256; never removed, never shortened - a shorter source is refused and said once; a NAS that does
not answer is waited for, one line at each end; its manifest names every file; the health says it in one
sentence.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

from compass import keeper as kept
from compass.everywhere import KEEPER_HOLDS, KEEPER_NOT_YET, KEEPER_REFUSED, KEEPER_WAITING, SENTENCES
from compass.keeper import KEPT, MANIFEST, REFUSED, REFUSED_NOW, Keeper, kind_of
from compass.publish import Part, PublishWorker
from compass.published_parts import KEEPER_EVERY, KEEPER_LANE, keeper_listings, keeper_parts

from tests.compass_support import make_settings, temp_root


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class AStore:
    """A recorder's store with a file of every kind, and a NAS archive folder of its own."""

    def __init__(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)
        self.archive = Path(self.settings.storage.directory)
        self.nas = Path(self.settings.storage.keeper_directory)
        self.files: dict[str, bytes] = {}
        self.put("state/positions/2026-09-28.jsonl", b'{"at":"2026-09-28T20:00:00Z","x":1}\n')
        self.put("state/positions/2026-09-29.jsonl", b'{"at":"2026-09-29T20:00:00Z","x":2}\n')
        self.put("state/positions/latest.json", b'{"x":2}')                     # never kept: not a record
        self.put("state/positions/own/CHINO-DESKTOP/2026-09-29.jsonl", b'{"at":"2026-09-29T20:00:01Z"}\n')
        self.put("state/positions/game-sessions.jsonl", b'{"started":"2026-09-29T19:00:00Z"}\n')
        self.put("state/drops/drops.jsonl", b'{"kind":"drop","key":"k1"}\n')
        self.put("state/karma/2026-09-29.jsonl", b'{"kind":"kill"}\n')
        self.put("state/trails/trails.json", b'{"trails":[]}')
        self.put("state/projects/projects.json", b'{"projects":[]}')
        self.put("state/command-center/mine.json", b'{"mine":[]}')
        for kind in ("account", "holdings", "exchange", "transactions"):
            self.put(f"archive/market/{kind}/2026-09-29/120000-abcd.jsonl.gz", kind.encode() * 10)

    def put(self, rel: str, data: bytes) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.files[rel] = data
        return path

    def keeper(self, **kw) -> Keeper:  # noqa: ANN003
        return Keeper(self.nas, self.state / "market", log=mock.MagicMock(), **kw)

    def a_round(self, keeper: Keeper) -> None:
        for part in keeper_parts(self.settings, keeper):
            keeper.publish(part)


class TheFirstRoundAndAfter(unittest.TestCase):
    def test_the_first_round_writes_every_file_and_the_manifest_names_each_with_its_sha256(self) -> None:
        store = AStore()
        keeper = store.keeper()
        store.a_round(keeper)
        manifest = json.loads((store.nas / MANIFEST).read_text(encoding="utf-8"))
        wanted = {"positions/2026-09-28.jsonl": "state/positions/2026-09-28.jsonl",
                  "positions/2026-09-29.jsonl": "state/positions/2026-09-29.jsonl",
                  "positions/own/CHINO-DESKTOP/2026-09-29.jsonl": "state/positions/own/CHINO-DESKTOP/2026-09-29.jsonl",
                  "positions/game-sessions.jsonl": "state/positions/game-sessions.jsonl",
                  "drops/drops.jsonl": "state/drops/drops.jsonl", "karma/2026-09-29.jsonl": "state/karma/2026-09-29.jsonl",
                  "own/trails.json": "state/trails/trails.json", "own/projects.json": "state/projects/projects.json",
                  "own/command-center-mine.json": "state/command-center/mine.json",
                  **{f"market/{k}/2026-09-29/120000-abcd.jsonl.gz": f"archive/market/{k}/2026-09-29/120000-abcd.jsonl.gz"
                     for k in ("account", "holdings", "exchange", "transactions")}}
        self.assertEqual(sorted(wanted), sorted(manifest["files"]))
        for rel, source in wanted.items():
            self.assertEqual(store.files[source], (store.nas / rel).read_bytes(), rel)
            self.assertEqual(sha(store.files[source]), manifest["files"][rel]["sha256"], rel)
            self.assertEqual(len(store.files[source]), manifest["files"][rel]["size"], rel)
        self.assertFalse((store.nas / "positions" / "latest.json").exists(), "latest.json is not a record")
        self.assertEqual(set(kept.KINDS), {kind for kind, n in manifest["kinds"].items() if n}, "every kind")
        self.assertTrue(keeper.words().startswith(KEEPER_HOLDS.format(clock="")[:30]), keeper.words())

    def test_a_reading_appended_reaches_the_archive_at_the_next_round_and_verifies(self) -> None:
        store = AStore()
        keeper = store.keeper()
        store.a_round(keeper)
        grown = store.files["state/positions/2026-09-29.jsonl"] + b'{"at":"2026-09-29T20:00:05Z","x":3}\n'
        store.put("state/positions/2026-09-29.jsonl", grown)
        copied = mock.MagicMock(wraps=kept._copy_hashing)
        with mock.patch.object(kept, "_copy_hashing", copied):
            store.a_round(keeper)
        self.assertEqual(1, copied.call_count, "only what changed is copied")
        self.assertEqual(grown, (store.nas / "positions/2026-09-29.jsonl").read_bytes())
        self.assertEqual(sha(grown), keeper.kept["positions/2026-09-29.jsonl"]["sha256"])

    def test_nothing_that_did_not_move_is_read_again(self) -> None:
        store = AStore()
        keeper = store.keeper()
        store.a_round(keeper)
        with mock.patch.object(kept, "_copy_hashing", side_effect=AssertionError("read again")):
            store.a_round(keeper)
        again = store.keeper()                          # a restart: its own record says what is kept
        with mock.patch.object(kept, "_copy_hashing", side_effect=AssertionError("read again")):
            store.a_round(again)


class NeverShorter(unittest.TestCase):
    def test_a_shorter_source_is_refused_said_once_and_in_the_sentence(self) -> None:
        store = AStore()
        keeper = store.keeper()
        store.a_round(keeper)
        before = (store.nas / "drops/drops.jsonl").read_bytes()
        store.put("state/drops/drops.jsonl", b"{}\n")                     # a made truncation
        store.a_round(keeper)
        store.put("state/drops/drops.jsonl", b"{}\n\n")                   # moved again, still shorter
        store.a_round(keeper)
        self.assertEqual(before, (store.nas / "drops/drops.jsonl").read_bytes(), "the archive keeps its length")
        said = [c for c in keeper.log.warning.call_args_list if "refused" in str(c)]
        self.assertEqual(1, len(said), "said once")
        self.assertIn(KEEPER_REFUSED.format(files="1 file", names="drops/drops.jsonl"), keeper.words())
        self.assertIn("drops/drops.jsonl", json.loads((store.nas / MANIFEST).read_text(encoding="utf-8"))["refused"])
        self.assertIn("drops/drops.jsonl", keeper.to_health()["refused"])

    def test_a_longer_source_after_a_refusal_is_kept_and_the_refusal_goes(self) -> None:
        store = AStore()
        keeper = store.keeper()
        store.a_round(keeper)
        store.put("state/drops/drops.jsonl", b"{}\n")
        store.a_round(keeper)
        longer = store.files["state/drops/drops.jsonl"] + b'{"kind":"drop","key":"k2","more":"and more"}\n' * 3
        store.put("state/drops/drops.jsonl", longer)
        store.a_round(keeper)
        self.assertEqual(longer, (store.nas / "drops/drops.jsonl").read_bytes())
        self.assertEqual({}, keeper.refused)

    def test_no_code_of_the_keeper_removes_or_empties_a_file_on_the_archive(self) -> None:
        source = inspect.getsource(kept)
        self.assertEqual(["landing.unlink(missing_ok=True)"], [line.strip().split("  ")[0] for line in source.splitlines()
                                                                if "unlink" in line or "rmtree" in line])
        self.assertNotIn("prune", inspect.getsource(keeper_parts))


class TheNASAway(unittest.TestCase):
    def test_it_waits_says_it_once_at_each_end_and_the_missed_files_go_first(self) -> None:
        store = AStore()
        keeper = store.keeper()
        store.a_round(keeper)
        store.put("state/positions/2026-09-29.jsonl", store.files["state/positions/2026-09-29.jsonl"] + b'{"x":9}\n')
        store.put("state/drops/drops.jsonl", store.files["state/drops/drops.jsonl"] + b'{"k":2}\n')
        publisher = mock.MagicMock(parts={})
        publisher.stop.is_set.return_value = False
        worker = PublishWorker(publisher, keeper_parts(store.settings, keeper), log=mock.MagicMock())
        with mock.patch.object(kept.nas, "look", side_effect=OSError("the NAS does not answer")):
            worker.run_once(KEEPER_LANE)
            worker._retry_at.clear()
            worker.run_once(KEEPER_LANE)
        self.assertIsNotNone(keeper.waiting_since)
        self.assertEqual(1, sum("does not answer" in str(c) for c in keeper.log.warning.call_args_list), "once")
        self.assertRegex(keeper.words(), r"^1 file waiting for the NAS since \d\d:\d\d$")
        order: list[str] = []
        real = kept._copy_hashing
        with mock.patch.object(kept, "_copy_hashing", side_effect=lambda s, l: order.append(Path(s).name) or real(s, l)):
            worker._retry_at.clear()
            worker._dirty.update(worker.parts)
            worker.run_once(KEEPER_LANE)
        self.assertIsNone(keeper.waiting_since)
        self.assertEqual(1, sum("answers again" in str(c) for c in keeper.log.info.call_args_list), "once")
        self.assertEqual({"2026-09-29.jsonl", "drops.jsonl"}, set(order))
        self.assertIn("holds every record up to", keeper.words())


class TheWorkerAndTheParts(unittest.TestCase):
    def test_a_keepers_part_goes_to_the_keeper_never_to_the_mirror(self) -> None:
        publisher, keeper = mock.MagicMock(parts={}), mock.MagicMock(parts={})
        publisher.stop.is_set.return_value = False
        worker = PublishWorker(publisher, [Part("kept-x", lambda: [], lane=KEEPER_LANE, keeper=keeper),
                                           Part("mirror-x", lambda: [])], log=mock.MagicMock())
        worker.run_once()
        self.assertEqual(["kept-x"], [c.args[0].name for c in keeper.publish.call_args_list])
        self.assertEqual(["mirror-x"], [c.args[0].name for c in publisher.publish.call_args_list])

    def test_its_parts_their_lane_and_cadence(self) -> None:
        parts = keeper_parts(make_settings(temp_root()), object())
        self.assertEqual(["kept-positions", "kept-drops", "kept-karma", "kept-own", "kept-market"], [p.name for p in parts])
        self.assertEqual({KEEPER_LANE}, {p.lane for p in parts})
        self.assertTrue(all(p.yields for p in parts), "each waits while a sweep runs")
        self.assertEqual((300.0, 60.0, 60.0, 60.0, 300.0), tuple(p.every for p in parts))
        self.assertEqual(KEEPER_EVERY, {p.name: p.every for p in parts})
        self.assertEqual(set(keeper_listings(make_settings(temp_root()))), {p.name for p in parts})

    def test_the_kinds_by_their_names(self) -> None:
        self.assertEqual("positions/own", kind_of("positions/own/CHINO-DESKTOP/2026-09-29.jsonl"))
        self.assertEqual("positions/game-sessions", kind_of("positions/game-sessions.jsonl"))
        self.assertEqual("positions", kind_of("positions/2026-09-29.jsonl"))
        self.assertEqual("market/account", kind_of("market/account/2026-09-29/120000-a.jsonl.gz"))

    def test_the_recorder_starts_it_with_its_publish_and_says_it(self) -> None:
        from compass import market

        body = inspect.getsource(market.MarketRecorder._start_publishing) if hasattr(market, "MarketRecorder") else \
            (Path(market.__file__).read_text(encoding="utf-8"))
        self.assertIn("parts += self._keeper_parts()", body)
        self.assertIn('"keeper": self._keeper_health(),', Path(market.__file__).read_text(encoding="utf-8"))


class TheSettingTheDietAndTheWords(unittest.TestCase):
    def test_the_setting_its_default_and_its_guard(self) -> None:
        from gw2api import settings as gs

        self.assertEqual("N:/GW2 Compass/archive", gs.DEFAULT_KEEPER_DIR)
        self.assertIn(("storage.keeper_directory", "the NAS archive"), gs.PATHS_IN_SETTINGS)

    def test_the_diet_never_touches_the_archive(self) -> None:
        from compass.archive_diet import places_never_touched

        settings = make_settings(temp_root())
        self.assertIn((str(settings.storage.keeper_directory), "the NAS archive"), places_never_touched(settings))

    def test_the_sentences_live_in_the_one_lookup(self) -> None:
        for sentence in (KEEPER_HOLDS, KEEPER_WAITING, KEEPER_REFUSED, KEEPER_NOT_YET):
            self.assertIn(sentence, SENTENCES)
        self.assertEqual("the NAS holds every record up to 17:05", KEEPER_HOLDS.format(clock="17:05"))
        self.assertEqual("3 files waiting for the NAS since 17:05", KEEPER_WAITING.format(files="3 files", clock="17:05"))
        self.assertEqual(KEEPER_NOT_YET, AStore().keeper().words(), "before its first round")

    def test_the_health_window_shows_it_on_the_recorders_row(self) -> None:
        from compass.health import _kept_cell

        cell = _kept_cell({"keeper": {"words": "the NAS holds every record up to 17:05", "kept": 12, "kept_bytes": 4096,
                                      "to": "N:/GW2 Compass/archive", "refused": {}, "waiting_files": 0}})
        self.assertEqual(("Kept on the NAS", "the NAS holds every record up to 17:05", False),
                         (cell.label, cell.value, cell.problem))
        self.assertTrue(_kept_cell({"keeper": {"words": "x", "refused": {"a": {}}}}).problem)
        self.assertIsNone(_kept_cell({}))


class TheCheckAsksIt(unittest.TestCase):
    def test_the_contract_the_measure_and_the_question(self) -> None:
        from compass.contracts.golden import ASKERS, load_questions

        store = AStore()
        self.assertEqual({}, kept.measure(store.settings), "no manifest yet: nothing to measure")
        store.a_round(store.keeper())
        said = kept.measure(store.settings)
        self.assertEqual((1, 1, 13), (said["every kind present"], said["no archive file shorter than its source"],
                                      said["files"]))
        (store.nas / "drops/drops.jsonl").write_bytes(b"")                   # the archive shortened by a stranger
        self.assertEqual(0, kept.measure(store.settings)["no archive file shorter than its source"])
        contract = json.loads((Path(kept.__file__).parent / "contracts" / "nas-keeper.json").read_text(encoding="utf-8"))
        self.assertEqual({"every kind present", "no archive file shorter than its source"},
                         {r["name"] for r in contract["requires"]})
        self.assertIn("the-nas-keeps-every-record", ASKERS)
        self.assertIn("the-nas-keeps-every-record", [q.id for q in load_questions()])
        ok, got, skipped = ASKERS["the-nas-keeps-every-record"]({"settings": store.settings})
        self.assertEqual((False, ""), (ok, skipped))


if __name__ == "__main__":
    unittest.main()
