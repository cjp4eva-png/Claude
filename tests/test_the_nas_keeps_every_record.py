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
from compass.everywhere import (KEEPER_FIRST_ROUND, KEEPER_HOLDS, KEEPER_NOT_YET, KEEPER_REFUSED, KEEPER_WAITING,
                               SENTENCES)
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
        # The overlay's places file a playing PC sent to the NAS (overlay 3, section 6): kept from the mirror's peers/.
        self.put("published/peers/CHINO-DESKTOP/places/places.jsonl", b'{"kind":"place","id":"p1"}\n')
        # A marker pack the playing PC carried to the NAS whole (block 44, section 2(b)): kept as dated copies.
        self.put("published/peers/CHINO-DESKTOP/markers/Made.taco", b"PK made pack bytes")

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



class EveryRecordOnlyAfterEveryPartsFirstRound(unittest.TestCase):
    """Block 37, section 4 (the check of f5bae75, Finding 4; his 78): 4 s after a scratch recorder started, with 36
    files kept and the market part (about 6,100 files) not begun, the health row read "the NAS holds every record up
    to 13:57", not red, while the same page said "publishing: 35 of 2,308 files".  Now the row says "every record"
    only once every part of the keeper has had its first round since the recorder started; before that, "The
    keeper's first round: N of M parts done." in the muted colour - nothing is wrong."""

    def test_the_first_round_counts_its_parts_and_then_holds_every_record(self) -> None:
        store = AStore()
        keeper = store.keeper()
        parts = keeper_parts(store.settings, keeper)
        self.assertEqual(KEEPER_NOT_YET, keeper.words(), "before any part has begun")
        for done, part in enumerate(parts[:-1], start=1):
            keeper.publish(part)
            self.assertEqual(KEEPER_FIRST_ROUND.format(done=done, parts=len(parts)), keeper.words())
        self.assertEqual("The keeper's first round: 6 of 7 parts done.", keeper.words())
        self.assertEqual({"done": 6, "parts": 7}, keeper.to_health()["first_round"])
        keeper.publish(parts[-1])
        self.assertRegex(keeper.words(), r"^the NAS holds every record up to \d\d:\d\d$")
        self.assertIsNone(keeper.to_health()["first_round"])

    def test_a_record_of_an_earlier_run_never_says_every_record_before_this_run_s_rounds(self) -> None:
        store = AStore()
        store.a_round(store.keeper())                # an earlier run: every part held, written in its record
        again = store.keeper()                       # the recorder started again
        parts = keeper_parts(store.settings, again)
        self.assertEqual(KEEPER_NOT_YET, again.words())
        again.publish(parts[0])
        self.assertEqual("The keeper's first round: 1 of 7 parts done.", again.words())

    def test_the_health_row_is_muted_while_the_first_round_goes_on(self) -> None:
        from compass.health import _kept_cell

        said = {"words": "The keeper's first round: 1 of 5 parts done.", "kept": 36, "kept_bytes": 4096,
                "to": "N:/x", "waiting_since": None, "waiting_files": 6094, "refused": {},
                "first_round": {"done": 1, "parts": 5}}
        cell = _kept_cell({"keeper": said})
        self.assertEqual(("The keeper's first round: 1 of 5 parts done.", False, True),
                         (cell.value, cell.problem, cell.muted), "its files on their way are not 'waiting'")
        self.assertTrue(cell.to_dict()["muted"])
        self.assertTrue(_kept_cell({"keeper": dict(said, waiting_since="2026-09-30T18:00:00+00:00")}).problem,
                        "a NAS that does not answer is red, first round or not")
        self.assertTrue(_kept_cell({"keeper": dict(said, refused={"a": {}})}).problem, "and so is a refusal")
        after = _kept_cell({"keeper": dict(said, words="the NAS holds every record up to 13:58", waiting_files=0,
                                           first_round=None)})
        self.assertEqual((False, False), (after.problem, after.muted))

    def test_a_nas_that_does_not_answer_in_the_first_round_is_said_as_ever(self) -> None:
        store = AStore()
        keeper = store.keeper()
        parts = keeper_parts(store.settings, keeper)
        keeper.publish(parts[0])
        keeper.waiting(OSError("the NAS does not answer"))
        self.assertTrue(keeper.words().startswith("0 files waiting for the NAS since "), keeper.words())

    def test_the_page_draws_the_muted_value(self) -> None:
        web = Path(kept.__file__).resolve().parent / "web"
        self.assertIn('(c.muted ? " muted" : "")', (web / "health.js").read_text(encoding="utf-8"))
        self.assertIn(".hcellvalue.muted{color:var(--muted)}", (web / "app.css").read_text(encoding="utf-8"))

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
                  **{f"market/{k}/2026-09-29/120000-abcd.jsonl.gz": f"archive/market/{k}/2026-09-29/120000-abcd.jsonl.gz"
                     for k in ("account", "holdings", "exchange", "transactions")},
                  "places/CHINO-DESKTOP/places.jsonl": "published/peers/CHINO-DESKTOP/places/places.jsonl"}
        # His own three files land as dated copies (block 35, section 2), each the newest of its name.
        for rel, source in (("own/trails.json", "state/trails/trails.json"),
                            ("own/projects.json", "state/projects/projects.json"),
                            ("own/command-center-mine.json", "state/command-center/mine.json")):
            newest = kept.newest_copy(store.nas, rel)
            self.assertIsNotNone(newest, rel)
            self.assertRegex(newest.name, r"^[a-z\-]+\.\d{8}T\d{6}Z\.json$")
            wanted[newest.relative_to(store.nas).as_posix()] = source
            self.assertEqual(rel, manifest["files"][newest.relative_to(store.nas).as_posix()]["of"])
        # ...and a marker pack, a dated copy too (block 44, section 2(b): rewritten whole, a newer one may be shorter).
        pack = kept.newest_copy(store.nas, "markers/CHINO-DESKTOP/Made.taco")
        self.assertIsNotNone(pack)
        self.assertRegex(pack.name, r"^Made\.\d{8}T\d{6}Z\.taco$")
        wanted[pack.relative_to(store.nas).as_posix()] = "published/peers/CHINO-DESKTOP/markers/Made.taco"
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


class HisOwnFilesAreDatedCopies(unittest.TestCase):
    """Block 35, section 2 (the check of 5583e8a, Finding 1; his 19): his trails, projects and pins get shorter by
    design - a deleted trail becomes a small note - so every change of one lands on the archive as a NEW DATED
    FILE beside the others; nothing of that kind is refused or overwritten; the newest is the current one."""

    def setUp(self) -> None:
        import datetime as dt

        self.store = AStore()
        self.clock = [dt.datetime(2026, 9, 30, 3, 15, 0, tzinfo=dt.timezone.utc)]
        self.keeper = self.store.keeper(now=lambda: self.clock[0])

    def later(self, seconds: int = 60) -> None:
        import datetime as dt

        self.clock[0] += dt.timedelta(seconds=seconds)

    def own_files(self) -> dict[str, bytes]:
        folder = self.store.nas / "own"
        return {path.name: path.read_bytes() for path in sorted(folder.iterdir()) if path.is_file()}

    def test_a_trail_deleted_lands_as_a_new_dated_copy_and_the_older_one_stays(self) -> None:
        from compass.trails import Trail, Trails

        trails = Trails(self.store.state)
        for n in range(3):
            trails.add(Trail(map_id=1206, name=f"made {n}", points=[[1.0 + i, 2.0 + n * i] for i in range(40)]))
        self.store.a_round(self.keeper)
        first = self.own_files()["trails.20260930T031500Z.json"]
        self.later()
        trails = Trails(self.store.state)                                       # read fresh, as the window does
        trails.remove(trails.trails[0].id)                                      # the product's own delete
        now = (self.store.state / "trails" / "trails.json").read_bytes()
        self.assertLess(len(now), len(first), "a delete makes the file shorter")
        self.store.a_round(self.keeper)
        files = self.own_files()
        self.assertEqual(first, files["trails.20260930T031500Z.json"], "the older copy is still there, untouched")
        self.assertEqual(now, files["trails.20260930T031600Z.json"], "the change is a new dated copy")
        self.assertEqual(self.store.nas / "own" / "trails.20260930T031600Z.json",
                         kept.newest_copy(self.store.nas, "own/trails.json"), "the newest is the current one")
        self.assertEqual({}, self.keeper.refused)
        self.assertEqual({}, json.loads((self.store.nas / MANIFEST).read_text(encoding="utf-8"))["refused"])
        self.assertRegex(self.keeper.words(), r"^the NAS holds every record up to \d\d:\d\d$")
        manifest = json.loads((self.store.nas / MANIFEST).read_text(encoding="utf-8"))["files"]
        self.assertEqual({"own/trails.20260930T031500Z.json", "own/trails.20260930T031600Z.json"},
                         {rel for rel, said in manifest.items() if said.get("of") == "own/trails.json"})
        self.assertEqual(sha(now), manifest["own/trails.20260930T031600Z.json"]["sha256"])
        self.assertTrue(any("kept a dated copy" in str(c) for c in self.keeper.log.info.call_args_list))

    def test_a_project_removed_and_a_pin_removed_land_the_same_way(self) -> None:
        self.store.put("state/projects/projects.json", b'{"projects":[{"name":"Aurora"},{"name":"Conflux"}]}')
        self.store.put("state/command-center/mine.json", b'{"pins":[{"id":"p1"},{"id":"p2"}]}')
        self.store.a_round(self.keeper)
        self.later()
        self.store.put("state/projects/projects.json", b'{"projects":[{"name":"Conflux"}]}')
        self.store.put("state/command-center/mine.json", b'{"pins":[{"id":"p2"}]}')
        self.store.a_round(self.keeper)
        files = self.own_files()
        self.assertIn(b"Aurora", files["projects.20260930T031500Z.json"])
        self.assertEqual(b'{"projects":[{"name":"Conflux"}]}', files["projects.20260930T031600Z.json"])
        self.assertIn(b"p1", files["command-center-mine.20260930T031500Z.json"])
        self.assertEqual(b'{"pins":[{"id":"p2"}]}', files["command-center-mine.20260930T031600Z.json"])
        self.assertEqual({}, self.keeper.refused)
        self.assertNotIn("refused", self.keeper.words())

    def test_emptied_is_kept_too_never_refused(self) -> None:
        self.store.a_round(self.keeper)
        self.later()
        self.store.put("state/trails/trails.json", b"")
        self.store.a_round(self.keeper)
        self.assertEqual(b"", self.own_files()["trails.20260930T031600Z.json"])
        self.assertEqual({}, self.keeper.refused)

    def test_the_same_bytes_under_a_new_time_make_no_new_copy(self) -> None:
        import os
        import time as _time

        self.store.a_round(self.keeper)
        self.later()
        path = self.store.state / "trails" / "trails.json"
        os.utime(path, (_time.time() + 5, _time.time() + 5))
        self.store.a_round(self.keeper)
        self.assertEqual(["command-center-mine.20260930T031500Z.json", "projects.20260930T031500Z.json",
                          "trails.20260930T031500Z.json"], sorted(self.own_files()))
        with mock.patch.object(kept, "_hash_shared", side_effect=AssertionError("read again")):
            self.store.a_round(self.keeper)                                  # nothing moved since: not even read

    def test_two_changes_in_one_second_never_overwrite_each_other(self) -> None:
        self.store.a_round(self.keeper)
        self.store.put("state/trails/trails.json", b'{"trails":["one"]}')
        self.store.a_round(self.keeper)                                      # the same clock second as the first
        self.store.put("state/trails/trails.json", b'{"trails":["two"]}')
        self.store.a_round(self.keeper)
        files = self.own_files()
        self.assertEqual(b'{"trails":[]}', files["trails.20260930T031500Z.json"])
        self.assertEqual(b'{"trails":["one"]}', files["trails.20260930T031501Z.json"])
        self.assertEqual(b'{"trails":["two"]}', files["trails.20260930T031502Z.json"])
        self.assertEqual("trails.20260930T031502Z.json", kept.newest_copy(self.store.nas, "own/trails.json").name)

    def test_block_34s_plain_copy_and_its_refusal_are_let_go_never_touched(self) -> None:
        # What block 34's keeper left: the plain own/trails.json on the archive, and a refusal of it in its record.
        (self.store.nas / "own").mkdir(parents=True)
        (self.store.nas / "own" / "trails.json").write_bytes(b'{"trails":["old","deleted later"]}')
        record = {"kept": {"own/trails.json": {"size": 34, "sha256": sha(b'{"trails":["old","deleted later"]}'),
                                               "source_mtime": 1, "verified_at": "2026-09-29T22:30:00+00:00"}},
                  "refused": {"own/trails.json": {"source_size": 13, "source_mtime": 2, "on_the_nas": 34,
                                                  "at": "2026-09-29T23:00:00+00:00"}}}
        (self.store.state / "market").mkdir(parents=True, exist_ok=True)
        (self.store.state / "market" / "keeper.json").write_text(json.dumps(record), encoding="utf-8")
        keeper = self.store.keeper(now=lambda: self.clock[0])
        self.assertEqual({}, keeper.refused, "a refusal of his own file is let go at the start")
        self.store.a_round(keeper)
        self.assertEqual(b'{"trails":["old","deleted later"]}', (self.store.nas / "own" / "trails.json").read_bytes())
        self.assertEqual(b'{"trails":[]}', self.own_files()["trails.20260930T031500Z.json"])
        self.assertEqual("trails.20260930T031500Z.json", kept.newest_copy(self.store.nas, "own/trails.json").name)
        self.assertIn("own/trails.json", keeper.kept, "block 34's plain copy stays listed: it is still there")
        self.assertNotIn("refused", keeper.words())

    def test_before_any_dated_copy_the_plain_copy_is_the_current_one(self) -> None:
        (self.store.nas / "own").mkdir(parents=True)
        (self.store.nas / "own" / "projects.json").write_bytes(b"{}")
        self.assertEqual(self.store.nas / "own" / "projects.json", kept.newest_copy(self.store.nas, "own/projects.json"))
        self.assertIsNone(kept.newest_copy(self.store.nas, "own/trails.json"))

    def test_the_records_that_only_grow_keep_the_never_shorter_rule(self) -> None:
        self.store.a_round(self.keeper)
        self.store.put("state/positions/2026-09-29.jsonl", b"{}\n")
        self.store.a_round(self.keeper)
        self.assertIn("positions/2026-09-29.jsonl", self.keeper.refused)
        # Only his own files and the marker packs (block 44, section 2(b)) are dated copies.
        self.assertFalse(any(kept.dated_of(rel) for rel in self.keeper.kept
                             if not rel.startswith(("own/", "markers/"))))

    def test_the_names(self) -> None:
        import datetime as dt

        at = dt.datetime(2026, 9, 30, 3, 15, 0, tzinfo=dt.timezone.utc)
        self.assertEqual("own/trails.20260930T031500Z.json", kept.dated_name("own/trails.json", at))
        self.assertEqual("own/command-center-mine.20260930T031500Z.json",
                         kept.dated_name("own/command-center-mine.json", at))
        self.assertEqual(("own/trails.json", "20260930T031500Z"), kept.dated_of("own/trails.20260930T031500Z.json"))
        self.assertIsNone(kept.dated_of("own/trails.json"))
        self.assertIsNone(kept.dated_of("own/trails.20260930T031500Z.json.publishing"))
        self.assertTrue(kept.dated("own/trails.json"))
        self.assertFalse(kept.dated("drops/drops.jsonl"))


class TheListIsReadFromTheNAS(unittest.TestCase):
    """Block 35, section 3 (the check of 5583e8a, Finding 2): with the keeper's record on this PC lost, the list on
    the NAS dropped from 11,626 files to 25 for 2.7 minutes and forgot every refused file.  At its first round the
    keeper reads the manifest on the archive first, and it never writes a shorter one."""

    MANY = 60

    def a_store(self) -> AStore:
        store = AStore()
        for n in range(self.MANY):
            store.put(f"archive/market/account/2026-09-28/{n:06d}-made.jsonl.gz", b"made %d" % n)
        return store

    def counts_written(self, keeper: Keeper) -> list[int]:
        """Every manifest the keeper writes, by the number of files it names."""
        written: list[int] = []
        real = kept.write_json_atomically

        def writing(path, data, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
            if Path(path).name == MANIFEST and Path(path).parent == keeper.root:
                written.append(len(data["files"]))
            return real(path, data, *args, **kwargs)

        patcher = mock.patch.object(kept, "write_json_atomically", side_effect=writing)
        patcher.start()
        self.addCleanup(patcher.stop)
        return written

    def refused_drops(self, store: AStore, keeper: Keeper) -> None:
        store.put("state/drops/drops.jsonl", b"{}\n")                         # shorter: refused
        store.a_round(keeper)
        self.assertIn("drops/drops.jsonl", keeper.refused)

    def manifest(self, store: AStore) -> dict:
        return json.loads((store.nas / MANIFEST).read_text(encoding="utf-8"))

    def check_taken_back(self, store: AStore, before: dict, why: str) -> None:
        again = store.keeper()
        written = self.counts_written(again)
        copied = mock.MagicMock(wraps=kept._copy_hashing)
        with mock.patch.object(kept, "_copy_hashing", copied):
            store.a_round(again)
        self.assertTrue(all(n >= len(before["files"]) for n in written), written)
        after = self.manifest(store)
        self.assertEqual(sorted(before["files"]), sorted(after["files"]), "not one file forgotten")
        self.assertEqual(sorted(before["refused"]), sorted(after["refused"]), "the refusal survives")
        self.assertIn("drops/drops.jsonl", again.refused)
        self.assertEqual(0, copied.call_count, "nothing on the archive is copied again")
        said = [str(c) for c in again.log.info.call_args_list if "read its list from the NAS archive" in str(c)]
        self.assertEqual(1, len(said), again.log.info.call_args_list)
        self.assertIn(why, said[0])
        self.assertEqual(len(before["files"]), len(json.loads((store.state / "market" / "keeper.json")
                                                             .read_text(encoding="utf-8"))["kept"]),
                         "the record on this PC is whole again")

    def test_a_lost_record_takes_the_list_on_the_nas(self) -> None:
        store = self.a_store()
        keeper = store.keeper()
        store.a_round(keeper)
        self.refused_drops(store, keeper)
        before = self.manifest(store)
        self.assertEqual(15 + self.MANY, len(before["files"]), "the store's 15 files (a marker pack among them)")
        (store.state / "market" / "keeper.json").unlink()                        # lost: a reinstall
        self.check_taken_back(store, before, "record_on_this_pc=missing")

    def test_an_unreadable_record_takes_the_list_on_the_nas(self) -> None:
        store = self.a_store()
        keeper = store.keeper()
        store.a_round(keeper)
        self.refused_drops(store, keeper)
        before = self.manifest(store)
        (store.state / "market" / "keeper.json").write_bytes(b"\x00" * 64)       # broken
        self.check_taken_back(store, before, "record_on_this_pc=unreadable")

    def test_a_record_naming_fewer_files_takes_the_rest(self) -> None:
        store = self.a_store()
        keeper = store.keeper()
        store.a_round(keeper)
        self.refused_drops(store, keeper)
        before = self.manifest(store)
        record = json.loads((store.state / "market" / "keeper.json").read_text(encoding="utf-8"))
        record["kept"] = dict(list(record["kept"].items())[:25])
        record["refused"] = {}
        (store.state / "market" / "keeper.json").write_text(json.dumps(record), encoding="utf-8")
        self.check_taken_back(store, before, "record_on_this_pc=25 files")

    def test_a_shorter_write_is_refused_said_once_and_the_next_round_writes_the_full_list(self) -> None:
        store = self.a_store()
        keeper = store.keeper()
        store.a_round(keeper)
        n = len(self.manifest(store)["files"])
        # Another keeper writes a longer list to the same archive (a second PC's, one day): this one never knew it.
        other = AStore()
        other.put("state/positions/own/LAPTOP/2026-09-29.jsonl", b'{"at":"2026-09-29T20:00:02Z"}\n')
        stranger = Keeper(store.nas, other.state / "market", log=mock.MagicMock())
        for part in keeper_parts(other.settings, stranger):
            stranger.publish(part)
        longer = len(self.manifest(store)["files"])
        self.assertGreater(longer, n)
        written = self.counts_written(keeper)
        grown = store.files["state/positions/2026-09-29.jsonl"] + b'{"x":7}\n'
        store.put("state/positions/2026-09-29.jsonl", grown)
        parts = keeper_parts(store.settings, keeper)
        keeper.publish(parts[0])                                               # kept-positions: its list is shorter
        self.assertEqual([], written, "no shorter list was written")
        self.assertEqual(longer, len(self.manifest(store)["files"]))
        refusals = [c for c in keeper.log.warning.call_args_list if "refused to write a shorter list" in str(c)]
        self.assertEqual(1, len(refusals))
        for part in parts[1:]:                                                 # the next round: the full list, once
            keeper.publish(part)
        self.assertEqual([longer], written)
        self.assertIn("positions/own/LAPTOP/2026-09-29.jsonl", self.manifest(store)["files"])
        self.assertEqual(sha(grown), self.manifest(store)["files"]["positions/2026-09-29.jsonl"]["sha256"],
                         "and its own change")
        store.a_round(keeper)
        self.assertEqual([longer], written, "nothing more to write")
        self.assertEqual(1, len([c for c in keeper.log.warning.call_args_list
                                 if "refused to write a shorter list" in str(c)]), "said once")

    def test_a_record_that_names_another_archive_is_not_this_archives_list(self) -> None:
        store = self.a_store()
        store.a_round(store.keeper())
        # The same state folder, a keeper pointed at another archive (a copied state, or a moved setting).
        elsewhere = store.root / "another-nas" / "archive"
        moved = Keeper(elsewhere, store.state / "market", log=mock.MagicMock())
        self.assertEqual("of another archive", moved.record_was)
        self.assertEqual({}, moved.kept, "not one file is kept there yet")
        for part in keeper_parts(store.settings, moved):
            moved.publish(part)
        there = json.loads((elsewhere / MANIFEST).read_text(encoding="utf-8"))
        dated_kinds = ("own/", "markers/")              # dated copies: each named by the moment it was kept
        records = sorted(rel for rel in self.manifest(store)["files"] if not rel.startswith(dated_kinds))
        self.assertEqual(records, sorted(rel for rel in there["files"] if not rel.startswith(dated_kinds)),
                         "every record copied there")
        self.assertEqual(["own/command-center-mine.json", "own/projects.json", "own/trails.json"],
                         sorted(said["of"] for rel, said in there["files"].items() if rel.startswith("own/")),
                         "and a dated copy of each of his own files")
        self.assertEqual(["markers/CHINO-DESKTOP/Made.taco"],
                         sorted(said["of"] for rel, said in there["files"].items() if rel.startswith("markers/")),
                         "and of the marker pack (block 44, section 2(b))")
        for rel in there["files"]:
            self.assertTrue((elsewhere / rel).is_file(), rel)
        self.assertTrue(any("names another archive" in str(c) for c in moved.log.info.call_args_list))

    def test_nothing_is_written_before_the_list_on_the_nas_is_read(self) -> None:
        store = self.a_store()
        store.a_round(store.keeper())
        before = (store.nas / MANIFEST).read_bytes()
        (store.state / "market" / "keeper.json").unlink()
        again = store.keeper()
        with mock.patch.object(kept.nas, "look", side_effect=OSError("the NAS does not answer")):
            for part in keeper_parts(store.settings, again):
                with self.assertRaises(OSError):
                    again.publish(part)
        self.assertEqual(before, (store.nas / MANIFEST).read_bytes())
        store.a_round(again)                                                   # the NAS answers again
        self.assertEqual(sorted(json.loads(before)["files"]), sorted(self.manifest(store)["files"]))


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
        self.assertEqual(["kept-positions", "kept-drops", "kept-karma", "kept-own", "kept-market", "kept-places",
                          "kept-markers"], [p.name for p in parts])
        self.assertEqual({KEEPER_LANE}, {p.lane for p in parts})
        self.assertTrue(all(p.yields for p in parts), "each waits while a sweep runs")
        self.assertEqual((300.0, 60.0, 60.0, 60.0, 300.0, 60.0, 300.0), tuple(p.every for p in parts))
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
        self.assertIn("keeping = self._keeper_parts()", body)
        self.assertIn('start_publishing(self.settings, "recorder", parts + keeping,', body)
        # ...and on a worker of their own where no mirror is named (block 40, section 1j).
        self.assertIn("self.publishing = start_keeping(self.settings, keeping, keeper=self.keeper, log=self.log)", body)
        self.assertIn('"keeper": self._keeper_health(),', Path(market.__file__).read_text(encoding="utf-8"))


class TheSettingTheDietAndTheWords(unittest.TestCase):
    def test_the_setting_its_default_and_its_guard(self) -> None:
        from gw2api import settings as gs

        # No default folder since block 36 (section 5): a settings file must name it, or there is no keeper.
        self.assertFalse(hasattr(gs, "DEFAULT_KEEPER_DIR"))
        self.assertIsNone(next(o for o in gs.OPTIONS if o.path == "storage.keeper_directory").default)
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
        self.assertEqual((1, 1, 15), (said["every kind present"], said["no archive file shorter than its source"],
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
