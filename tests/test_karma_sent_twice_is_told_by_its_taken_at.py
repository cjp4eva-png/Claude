"""A karma line held twice with one taken_at was sent twice (block 59, section 1).

His 12 Oct copy on the NAS is gone (the window tidies a day a week after the recorder took it), so that day is judged
by the master alone - and its two identical "self" lines, both taken at 2026-10-12T04:03:27.356558Z, failed check.  One
merge pass stamps every line it takes with one moment (compass.peers, one self.now() a pass), so two identical lines
with the same taken_at came from the copy itself; a real double take comes from two passes, two taken_at.  Where the
copy is gone, identical add-on lines of one PC and day are taken twice only when their taken_at differ.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.contracts import golden
from compass.contracts.contract import load_contracts
from compass.contracts.measure import measure as measure_contract
from compass.karma import record

MACHINE = "CHINO-DESKTOP"
DAY = "2026-10-12.jsonl"
SELF = b'{"t":"2026-10-12T04:02:00.508Z","ev_time":null,"kind":"self","character":"Remamis"}'
KILL = b'{"t":"2026-10-12T04:02:09.100Z","ev_time":1,"kind":"tagged","character":"Remamis","name":"Mark II Golem"}'
ONE_PASS = "2026-10-12T04:03:27.356558+00:00"
NEXT_PASS = "2026-10-12T05:10:00.123456+00:00"


class SentTwiceIsToldByItsTakenAt(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.state = root / "state"
        self.published = root / "published"
        record.master_folder(self.state).mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def master(self, *taken: tuple[bytes, str]) -> None:
        record.master_path(self.state, DAY).write_bytes(b"".join(record.marked(raw, MACHINE, at) for raw, at in taken))

    def settings(self) -> SimpleNamespace:
        return SimpleNamespace(storage=SimpleNamespace(state_directory=str(self.state),
                                                       published_directory=str(self.published)))

    def test_one_pass_taking_a_line_twice_is_not_taken_twice(self) -> None:
        self.master((SELF, ONE_PASS), (SELF, ONE_PASS), (KILL, ONE_PASS))
        said = record.measure(self.state, self.published)
        self.assertEqual(1, said["no line taken twice"])
        self.assertEqual(1, said["day files judged by the master alone"])

    def test_two_passes_taking_one_line_is_taken_twice(self) -> None:
        self.master((SELF, ONE_PASS), (KILL, ONE_PASS), (KILL, NEXT_PASS))
        self.assertEqual(0, record.measure(self.state, self.published)["no line taken twice"])
        # Held twice by one pass, then once more by the next: still two moments.
        self.master((SELF, ONE_PASS), (SELF, ONE_PASS), (SELF, NEXT_PASS))
        self.assertEqual(0, record.measure(self.state, None)["no line taken twice"])

    def test_the_same_line_of_two_pcs_is_judged_apart(self) -> None:
        record.master_path(self.state, DAY).write_bytes(record.marked(SELF, MACHINE, ONE_PASS)
                                                        + record.marked(SELF, "LAPTOP", NEXT_PASS))
        self.assertEqual(1, record.measure(self.state, self.published)["no line taken twice"])

    def test_with_the_copy_present_the_copy_still_judges(self) -> None:
        copy = self.published / "peers" / MACHINE / "karma" / DAY
        copy.parent.mkdir(parents=True)
        copy.write_bytes(SELF + b"\n" + KILL + b"\n")
        # One taken_at, but the PC sent the line once: taken twice.
        self.master((SELF, ONE_PASS), (SELF, ONE_PASS), (KILL, ONE_PASS))
        said = record.measure(self.state, self.published)
        self.assertEqual(0, said["no line taken twice"])
        self.assertEqual((1, 0), (said["day files judged against their copy on the NAS"],
                                  said["day files judged by the master alone"]))

    def test_check_s_words_and_the_golden_question(self) -> None:
        self.master((SELF, ONE_PASS), (SELF, ONE_PASS), (KILL, ONE_PASS))
        self.assertEqual("1 day file judged by the master by taken_at, its copy on the NAS gone (there the same line "
                         "twice counts as taken twice only when taken at two different moments)",
                         record.judged_words(record.measure(self.state, self.published)))
        contract = load_contracts()["karma-record"]
        self.assertIn("only when their taken_at differ", contract.what)
        counts = measure_contract(contract, rows={}, state_dir=str(self.state), settings=self.settings())
        self.assertEqual(1, counts["no line taken twice"])
        ok, said = golden._a_drop_too_long_before_a_kill_counts_for_no_creature({"settings": self.settings()})
        self.assertTrue(ok, said)
        self.master((SELF, ONE_PASS), (KILL, ONE_PASS), (KILL, NEXT_PASS))
        ok, said = golden._a_drop_too_long_before_a_kill_counts_for_no_creature({"settings": self.settings()})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
