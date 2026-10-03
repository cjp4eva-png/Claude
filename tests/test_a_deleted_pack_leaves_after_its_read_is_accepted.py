"""Block 46, (a) (the block-45 check's Finding 11 and T34): A PACK HE DELETED FROM BLISH LEAVES COMPASS'S COPY ONLY AFTER
THE READ WITHOUT IT IS ACCEPTED, AND HIS OWN DELETIONS PASS THE FLOORS.

In the check's run Lady Elyssa was deleted from the scratch Blish folder: the fetch took her archive out of the copy
first, then the read was refused by the contract's floor ("markers 2,974 of 3,000") - the copy in use still named 17
packs while the copy here held 16 archives, and the refused read was tried again at every pass.  Now the pipeline tells
a source when a read is ACCEPTED (``after_accepted``: put in use and past the golden questions, or the same as the copy
in use) and the packs source takes a gone pack out only then; and a read of exactly the packs the joined lists of his
Blish folders name, every one read whole, is never refused by a count floor - his folders are the truth about his
packs - while any other read (a corrupt or half-read set) meets the floors as before.  On made packs (never his).
"""

from __future__ import annotations

import json
import shutil
import time
import unittest
from pathlib import Path
from typing import Any

from compass.pipeline import Fetched, ReferenceSource, ReferenceStore, Validation, contract_problems

from tests.compass_support import FakeClock, make_settings, temp_root
from tests.test_the_packs_and_the_walked_network import a_pack


class Hooked(ReferenceSource):
    """A made source that writes down every accepted read."""

    name = "estreya"
    kind = "test"
    confidence = "curated"
    description = "made"
    live_filename = "data.json"
    default_cadence_days = 7
    default_auto_adopt = True

    def __init__(self) -> None:
        self.rows = list(range(10))
        self.fail = False
        self.accepted: list[tuple[str, bool]] = []

    def fetch(self, staging: Path, settings: Any) -> Fetched:
        if self.fail:
            raise OSError("the upstream did not answer")
        staging.mkdir(parents=True, exist_ok=True)
        path = staging / self.live_filename
        path.write_text(json.dumps({"rows": self.rows}), encoding="utf-8")
        return Fetched(path=path, origin="made://")

    def validate(self, path: Path) -> Validation:
        return Validation(counts={"rows": len(json.loads(path.read_text(encoding="utf-8"))["rows"])})

    def after_accepted(self, store: Any, read: Path, now: Any) -> None:
        self.accepted.append((Path(read).name, Path(read).is_file()))


class ThePipelineSaysWhenAReadIsAcceptedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.source = Hooked()
        self.refuse: list[str] = []

    def store(self, **overrides: Any) -> ReferenceStore:
        return ReferenceStore(make_settings(self.root, **overrides), [self.source], clock=FakeClock(),
                              verify=lambda name: list(self.refuse))

    def test_adopted_and_past_the_golden_questions_then_and_only_then(self) -> None:
        self.assertEqual("adopted", self.store().refresh("estreya").action)
        self.assertEqual([("data.json", True)], self.source.accepted, "called once, with the copy in use")

    def test_the_same_as_the_copy_in_use_is_accepted_too(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.assertEqual("unchanged", store.refresh("estreya", force=True).action)
        self.assertEqual(2, len(self.source.accepted))
        self.assertTrue(self.source.accepted[1][1], "with the read's own file, still there when it is called")

    def test_never_for_a_refused_or_failed_read(self) -> None:
        store = self.store()
        store.refresh("estreya")
        self.source.accepted.clear()
        self.source.rows = [1]                                          # 10 -> 1: a collapse
        self.assertEqual("rejected", store.refresh("estreya", force=True).action)
        self.source.fail = True
        self.assertEqual("failed", store.refresh("estreya", force=True).action)
        self.source.fail, self.source.rows = False, list(range(12))
        self.refuse = ["a golden question no longer answers"]
        self.assertEqual("rejected", store.refresh("estreya", force=True).action, "the copy in use put back")
        self.assertEqual([], self.source.accepted)

    def test_held_for_review_then_adopted_by_him(self) -> None:
        self.store().refresh("estreya")
        self.source.accepted.clear()
        self.source.rows = list(range(11))
        store = self.store(auto_adopt={"estreya": False})
        self.assertEqual("needs_review", store.refresh("estreya", force=True).action)
        self.assertEqual([], self.source.accepted, "held back is not accepted")
        self.assertEqual("adopted", store.adopt_pending("estreya").action)
        self.assertEqual([("data.json", True)], self.source.accepted)

    def test_the_floors_can_be_set_aside_and_what_must_be_there_still_asked(self) -> None:
        counts = {"packs": 1, "trails": 9, "trail_files": 9, "maps": 1, "markers": 2}
        self.assertTrue(any("below the contract's floor" in p for p in contract_problems("blish-packs", counts)))
        self.assertEqual([], contract_problems("blish-packs", counts, floors=False))
        missing = contract_problems("blish-packs", {"packs": 1}, floors=False)
        self.assertEqual(1, len(missing))
        self.assertIn("the contract requires fields this does not have", missing[0])


class TheCopyFollowsAnAcceptedReadTests(unittest.TestCase):
    """The packs source with the contract's floors on (made packs sit far under every floor: 8 packs, 7,000 trails,
    5,000 trail files, 3,000 markers), the way the refresh job runs it."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root, check_contracts=True)
        self.packs = Path(self.settings.reference.directory) / "blish-packs"
        self.packs.mkdir(parents=True)
        a_pack(self.packs / "Made.taco", mtime=time.time() - 3600)
        a_pack(self.packs / "Gone.taco", map_id=1551, mtime=time.time() - 3600)
        self.lists = Path(self.settings.storage.published_directory) / "peers" / "CHINO-DESKTOP" / "markers"
        self.lists.mkdir(parents=True)
        self.refuse: list[str] = []
        self.seen: list[bool] = []

    def listed(self, *names: str) -> None:
        (self.lists / "packs-in-blish.json").write_text(
            json.dumps({"machine": "CHINO-DESKTOP", "written_at": "2026-10-03T12:00:00+00:00",
                        "packs": {name: [1, 1] for name in names}}), encoding="utf-8")

    def store(self) -> ReferenceStore:
        from compass.routes.source import BlishPacksSource

        def verify(name: str) -> list[str]:
            # The golden questions are asked with the new copy in use and before the read is accepted: whether
            # Gone.taco is still in the copy here at that moment.
            self.seen.append((self.packs / "Gone.taco").is_file())
            return list(self.refuse)

        return ReferenceStore(self.settings, [BlishPacksSource()], verify=verify)

    def in_use(self) -> list[str]:
        return [p["name"] for p in json.loads((self.packs / "packs.json").read_text(encoding="utf-8"))["packs"]]

    def test_exactly_his_listed_packs_pass_every_floor(self) -> None:
        self.listed("Made.taco", "Gone.taco")
        outcome = self.store().refresh("blish-packs")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual({"packs": 2, "trails": 18, "trail_files": 18, "maps": 2, "markers": 4}, outcome.counts)

    def test_the_gone_pack_leaves_the_copy_only_after_the_read_is_accepted(self) -> None:
        self.listed("Made.taco", "Gone.taco")
        self.store().refresh("blish-packs")
        self.seen.clear()
        self.listed("Made.taco")
        outcome = self.store().refresh("blish-packs")
        self.assertEqual("adopted", outcome.action, outcome.message)
        self.assertEqual([True], self.seen, "still in the copy while the read was judged")
        self.assertFalse((self.packs / "Gone.taco").exists(), "taken out once the read was accepted")
        self.assertEqual(["Made.taco"], self.in_use())
        said = json.loads((self.packs / "packs.json").read_text(encoding="utf-8"))
        self.assertEqual(["Gone.taco"], said["taken out this time"])
        self.assertEqual(["Made.taco"], said["his Blish folders list"])

    def test_a_half_read_set_meets_the_floors_and_a_refused_read_leaves_the_copy_whole(self) -> None:
        self.listed("Made.taco", "Gone.taco")
        self.store().refresh("blish-packs")
        # Listed but not carried to the NAS yet: the read is not his whole list.
        self.listed("Made.taco", "Unsent.taco")
        outcome = self.store().refresh("blish-packs")
        self.assertEqual("rejected", outcome.action)
        self.assertIn("below the contract's floor", outcome.message)
        self.assertTrue((self.packs / "Gone.taco").is_file(), "a refused read leaves the copy whole")
        self.assertEqual(["Gone.taco", "Made.taco"], sorted(self.in_use()), "the copy in use as it was")

    def test_a_corrupt_pack_meets_the_floors(self) -> None:
        self.listed("Made.taco", "Gone.taco")
        self.store().refresh("blish-packs")
        (self.packs / "Broken.taco").write_bytes(b"not an archive")
        self.listed("Made.taco", "Broken.taco")
        outcome = self.store().refresh("blish-packs")
        self.assertEqual("rejected", outcome.action, "every pack listed, but one read with a problem")
        self.assertTrue((self.packs / "Gone.taco").is_file())

    def test_refused_by_a_golden_question_the_copy_stays_whole(self) -> None:
        self.listed("Made.taco", "Gone.taco")
        self.store().refresh("blish-packs")
        self.listed("Made.taco")
        self.refuse = ["Lowland Shore's network ..."]
        outcome = self.store().refresh("blish-packs")
        self.assertEqual("rejected", outcome.action)
        self.assertTrue((self.packs / "Gone.taco").is_file(), "never taken out: the read was not accepted")
        self.assertEqual(["Gone.taco", "Made.taco"], sorted(self.in_use()), "the copy in use put back")

    def test_a_pack_left_behind_goes_at_the_next_accepted_read(self) -> None:
        self.listed("Made.taco")
        self.store().refresh("blish-packs")
        self.assertFalse((self.packs / "Gone.taco").exists())
        a_pack(self.packs / "Gone.taco", map_id=1551, mtime=time.time() - 3600)     # a take-out that did not happen
        self.assertFalse(self.store().is_due("blish-packs")[0], "not listed: not read, so nothing new")
        self.assertEqual("unchanged", self.store().refresh("blish-packs", force=True).action)
        self.assertFalse((self.packs / "Gone.taco").exists(), "the same read, accepted again: taken out")


if __name__ == "__main__":
    unittest.main()
