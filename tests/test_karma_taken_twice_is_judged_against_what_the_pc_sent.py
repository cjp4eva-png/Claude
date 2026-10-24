"""A karma line is "taken twice" only against what the PC sent (block 58, section 1).

The karma add-on itself wrote the first line of CHINO-DESKTOP's 12 Oct day file twice; its copy on the NAS
(peers/CHINO-DESKTOP/karma/2026-10-12.jsonl) holds the same bytes and the master rightly holds both - yet `check`
said "2 need attention" (the contract karma-record and the golden question
a-drop-too-long-before-a-kill-counts-for-no-creature).  Now a line is taken twice only when the master holds it more
often than the PC's copy on the NAS holds it, read as the merge reads it; where that copy is gone (tidied away a week
after the recorder took it whole) the master alone judges, as before, and check's line says so.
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
TAKEN_AT = "2026-10-12T04:03:27.000000+00:00"


class TakenTwiceAgainstWhatThePCSent(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.state = root / "state"
        self.published = root / "published"
        record.master_folder(self.state).mkdir(parents=True)
        self.copy = self.published / "peers" / MACHINE / "karma" / DAY

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def master(self, *lines: bytes) -> None:
        record.master_path(self.state, DAY).write_bytes(b"".join(record.marked(raw, MACHINE, TAKEN_AT) for raw in lines))

    def sent(self, *lines: bytes, tail: bytes = b"") -> None:
        self.copy.parent.mkdir(parents=True, exist_ok=True)
        self.copy.write_bytes(b"".join(raw + b"\n" for raw in lines) + tail)

    def settings(self) -> SimpleNamespace:
        return SimpleNamespace(storage=SimpleNamespace(state_directory=str(self.state),
                                                       published_directory=str(self.published)))

    def test_a_line_the_add_on_wrote_twice_is_not_taken_twice(self) -> None:
        self.sent(SELF, SELF, KILL)
        self.master(SELF, SELF, KILL)
        said = record.measure(self.state, self.published)
        self.assertEqual(1, said["no line taken twice"])
        self.assertEqual((1, 0), (said["day files judged against their copy on the NAS"],
                                  said["day files judged by the master alone"]))

    def test_a_line_held_more_often_than_the_copy_holds_it_is_taken_twice(self) -> None:
        self.sent(SELF, KILL)
        self.master(SELF, KILL, SELF)
        self.assertEqual(0, record.measure(self.state, self.published)["no line taken twice"])
        self.sent(SELF, SELF, KILL)
        self.master(SELF, SELF, KILL, SELF)          # three in the master, two sent
        self.assertEqual(0, record.measure(self.state, self.published)["no line taken twice"])

    def test_the_copy_is_read_as_the_merge_reads_it(self) -> None:
        # A part line after the last line end is not a line yet: the merge has not taken it, nor does it count.
        self.sent(SELF, KILL, tail=SELF)
        self.master(SELF, KILL, SELF)
        self.assertEqual(0, record.measure(self.state, self.published)["no line taken twice"])

    def test_a_line_held_once_is_never_taken_twice(self) -> None:
        # A copy written anew no longer holds an old line: the master's one line of it is still one.
        self.sent(KILL)
        self.master(SELF, KILL)
        self.assertEqual(1, record.measure(self.state, self.published)["no line taken twice"])

    def test_where_the_copy_is_gone_the_master_alone_judges_and_says_so(self) -> None:
        # Block 59: there the same line twice is taken twice only when taken at two different moments.
        self.master(SELF, KILL)
        record.master_path(self.state, DAY).open("ab").write(record.marked(SELF, MACHINE, "2026-10-12T05:10:00+00:00"))
        for published in (self.published, None):
            said = record.measure(self.state, published)
            self.assertEqual(0, said["no line taken twice"])
            self.assertEqual((0, 1), (said["day files judged against their copy on the NAS"],
                                      said["day files judged by the master alone"]))
        self.assertEqual("1 day file judged by the master by taken_at, its copy on the NAS gone (there the same line "
                         "twice counts as taken twice only when taken at two different moments)",
                         record.judged_words(record.measure(self.state, self.published)))
        self.master(SELF, KILL)
        self.assertEqual(1, record.measure(self.state, self.published)["no line taken twice"])

    def test_check_s_words_name_how_each_day_was_judged(self) -> None:
        self.sent(SELF, SELF, KILL)
        self.master(SELF, SELF, KILL)
        record.master_path(self.state, "2026-10-01.jsonl").write_bytes(record.marked(KILL, MACHINE, TAKEN_AT))
        said = record.measure(self.state, self.published)
        self.assertEqual("1 day file judged against its copy on the NAS, 1 day file judged by the master by taken_at, "
                         "its copy on the NAS gone (there the same line twice counts as taken twice only when taken at "
                         "two different moments)",
                         record.judged_words(said))
        record.master_path(self.state, "2026-10-01.jsonl").unlink()
        self.assertEqual("a line taken twice judged against what the PC sent: 1 day file against its copy on the NAS",
                         record.judged_words(record.measure(self.state, self.published)))

    def test_the_contract_and_the_golden_question_read_the_same_measure(self) -> None:
        contract = load_contracts()["karma-record"]
        self.sent(SELF, SELF, KILL)
        self.master(SELF, SELF, KILL)
        counts = measure_contract(contract, rows={}, state_dir=str(self.state), settings=self.settings())
        self.assertEqual(1, counts["no line taken twice"])
        ok, said = golden._a_drop_too_long_before_a_kill_counts_for_no_creature({"settings": self.settings()})
        self.assertTrue(ok, said)
        self.master(SELF, SELF, SELF, KILL)
        counts = measure_contract(contract, rows={}, state_dir=str(self.state), settings=self.settings())
        self.assertEqual(0, counts["no line taken twice"])
        ok, said = golden._a_drop_too_long_before_a_kill_counts_for_no_creature({"settings": self.settings()})
        self.assertFalse(ok)
        self.assertEqual("a line of the karma record is not whole, or was taken twice", said)


if __name__ == "__main__":
    unittest.main()
