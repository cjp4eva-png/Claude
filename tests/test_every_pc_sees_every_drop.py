"""The drop record on the NAS, so every PC sees every drop (block 18, section 6; his
"Agreed" of 24 September 06:40; block-17 report finding 10).

Until this block a drop only the recorder heard - his window closed, as on the
night of 23 September - showed on DEDICATED-PC's Drops tab and never on
CHINO-DESKTOP's: the recorder's merged record was not among the published parts.
Now the recorder publishes it whole, a minute at a time when it changed, the
viewer's copy takes it, and a window on a PC that only views reads two records:
its own, and the merged one.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass import droprecord, local_copy, nas
from compass.droprecord import fold, record_path
from compass.local_copy import LocalCopy
from compass.publish import Publisher
from compass.published_parts import DROPS_PUBLISHED, recorder_parts

from tests.compass_support import make_settings, temp_root
from tests.test_the_drops_tab_joins_new_and_old import DUST, a_graph, a_line, at7
from tests.test_the_local_copy import Heard, a_full_mirror
from tests.test_the_viewer import viewer_settings


def write_lines(path: Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as out:
        for line in lines:
            out.write(json.dumps(line) + "\n")


def the_fixture() -> tuple[list[dict], list[dict]]:
    """60 lines: 40 drops only the recorder heard (DEDICATED-PC), 10 drops only this
    PC heard and not yet merged, and 10 this PC heard that are in both records -
    its own lines, merged into the published one."""
    recorder_only = [a_line(at7(12, n // 60, n % 60), {DUST: 1 + n % 3}, ordinal=n + 1, machine="DEDICATED-PC")
                     for n in range(40)]
    ours_in_both = [a_line(at7(13, 0, n), {DUST: 5}, ordinal=100 + n, machine="CHINO-DESKTOP", where=None)
                    for n in range(10)]
    ours_only = [a_line(at7(14, 0, n), {DUST: 7}, ordinal=200 + n, machine="CHINO-DESKTOP") for n in range(10)]
    for line in ours_in_both + ours_only:
        line["map_id"], line["map_name"], line["where_from"] = 1330, "Hearth's Glow", droprecord.FROM_THE_GAME
    own = ours_in_both + ours_only
    published = recorder_only + ours_in_both
    return own, published


class TheRecordIsPublishedTests(unittest.TestCase):
    def setUp(self) -> None:
        nas.forget()
        local_copy._READ.clear()
        self.base = temp_root()
        self.recorder = make_settings(self.base / "dedicated")
        self.mirror = Path(self.recorder.storage.published_directory)

    def tearDown(self) -> None:
        nas.forget()

    def test_a_recorder_run_publishes_the_part_and_a_viewers_copy_takes_it(self) -> None:
        a_full_mirror(self.mirror)                               # the rest of what DEDICATED-PC publishes
        _, published = the_fixture()
        record = record_path(self.recorder.storage.state_directory)
        write_lines(record, published)
        parts = {part.name: part for part in recorder_parts(self.recorder)}
        self.assertIn("drops", parts)
        self.assertEqual(60.0, parts["drops"].every, "a minute at a time")
        publisher = Publisher(self.mirror, Path(self.recorder.storage.state_directory) / "market",
                              program="recorder", log=Heard())
        publisher.publish(parts["drops"])
        on_the_nas = self.mirror / DROPS_PUBLISHED
        self.assertEqual(record.read_bytes(), on_the_nas.read_bytes())
        self.assertIn("drops", json.loads((self.mirror / "published.json").read_text(encoding="utf-8"))["parts"])
        viewer_root = self.base / "chino"
        copy = viewer_root / "copy"
        settings = viewer_settings(self.mirror, viewer_root, local_copy=str(copy))
        LocalCopy(settings, log=Heard()).refresh()
        self.assertEqual(record.read_bytes(), (copy / DROPS_PUBLISHED).read_bytes(), "the file's bytes equal")

    def test_a_changed_record_is_published_again(self) -> None:
        _, published = the_fixture()
        record = record_path(self.recorder.storage.state_directory)
        write_lines(record, published[:10])
        part = {p.name: p for p in recorder_parts(self.recorder)}["drops"]
        publisher = Publisher(self.mirror, Path(self.recorder.storage.state_directory) / "market",
                              program="recorder", log=Heard())
        publisher.publish(part)
        write_lines(record, published)
        publisher.publish(part)
        self.assertEqual(record.read_bytes(), (self.mirror / DROPS_PUBLISHED).read_bytes())


class TheViewerReadsBothRecordsTests(unittest.TestCase):
    def setUp(self) -> None:
        nas.forget()
        self.base = temp_root()
        self.mirror = self.base / "mirror"
        a_full_mirror(self.mirror)
        viewer_root = self.base / "chino"
        self.copy = viewer_root / "copy"
        self.settings = viewer_settings(self.mirror, viewer_root, local_copy=str(self.copy))
        from compass.server import AppState

        self.state = AppState(self.settings)
        self.own, self.published = the_fixture()
        write_lines(record_path(self.settings.storage.state_directory), self.own)
        write_lines(self.copy / DROPS_PUBLISHED, self.published)

    def tearDown(self) -> None:
        nas.forget()

    def drops(self) -> list[dict]:
        return fold(self.state._record_lines())

    def test_one_row_per_drop_the_count_is_the_distinct_keys(self) -> None:
        lines = self.state._record_lines()
        self.assertEqual(60, len(self.own) + len(self.published) - 10, "60 distinct lines, 10 in both")
        self.assertEqual(60, len(lines))
        self.assertEqual(len({line["key"] for line in self.own + self.published}), len(lines))
        self.assertEqual(60, len(self.drops()))

    def test_a_drop_only_the_recorder_heard_shows_once_seen_by_dedicated_pc(self) -> None:
        theirs = [d for d in self.drops() if d["seen_by"] == ["DEDICATED-PC"]]
        self.assertEqual(40, len(theirs))
        self.assertTrue(all(d["map_id"] is None for d in theirs), "the recorder never knows where he stood")
        events = droprecord.to_events(theirs[0], a_graph())
        self.assertEqual("DEDICATED-PC", events[0].machine)

    def test_a_drop_in_both_shows_once_with_this_pcs_own_line(self) -> None:
        both = {line["key"] for line in self.own} & {line["key"] for line in self.published}
        self.assertEqual(10, len(both))
        rows = [d for d in self.drops() if set(d["keys"]) & both]
        self.assertEqual(10, len(rows))
        self.assertTrue(all((d["map_id"], d["map_name"]) == (1330, "Hearth's Glow") for d in rows))

    def test_the_two_hearings_of_one_message_fold_into_one(self) -> None:
        heard_here = a_line(at7(15, 0, 0), {DUST: 9}, ordinal=900, machine="CHINO-DESKTOP")
        heard_there = a_line(at7(15, 0, 0), {DUST: 9}, ordinal=901, machine="DEDICATED-PC")
        heard_here["map_id"] = 1330
        write_lines(record_path(self.settings.storage.state_directory), self.own + [heard_here])
        write_lines(self.copy / DROPS_PUBLISHED, self.published + [heard_there])
        folded = [d for d in self.drops() if d["at"] == heard_here["at"]]
        self.assertEqual(1, len(folded))
        self.assertEqual(["CHINO-DESKTOP", "DEDICATED-PC"], folded[0]["seen_by"])
        self.assertEqual(1330, folded[0]["map_id"])

    def test_the_pc_that_records_reads_its_own_file_only(self) -> None:
        from compass.server import AppState

        recorder = make_settings(self.base / "dedicated")
        state = AppState(recorder)
        self.assertIsNone(state.published_record_path())
        write_lines(record_path(recorder.storage.state_directory), self.published)
        self.assertEqual(50, len(state._record_lines()))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
