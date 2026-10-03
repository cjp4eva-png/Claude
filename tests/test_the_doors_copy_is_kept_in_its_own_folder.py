"""Block 44, section 1(b) (his 272; the block-43 check's Finding 5): the door's copy of his state leaves the temporary
folder for the door's own folder, ``state\\door\\copy``.

Windows' Storage Sense deletes week-old files under Temp, and the door - running for days - only ever copied a file
again when HIS file changed: a copied file Storage Sense took (an old day's positions, a karma day) stayed gone until
the door restarted.  Now the copy lives beside the door's other files, kept between its starts; each start looks at
every file against his (size and time) - a missing one is noticed and copied again, a changed one copied again, one
his state no longer has taken away - and a file copied carries his file's own time, so the next start knows it.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from compass.mcp import door as door_module
from compass.mcp.door import COPY_DIRNAME, copy_folder, door_folder, judged_folder, read_door, setup, switch
from compass.mcp.world import OWNER_FILE, PREFIX, SKIPPED_FOLDERS, StateCopy, World

from tests.compass_support import make_settings, temp_root
from tests.test_the_door import a_free_port


def a_folder(test: unittest.TestCase) -> Path:
    root = temp_root()
    test.addCleanup(shutil.rmtree, root, True)
    return root


class AState:
    """What the World's state factory makes: a state that loads at once."""

    judged_folder = None
    loaded = False

    def load(self) -> None:
        self.loaded = True

    def recorded_drop_days(self) -> list[str]:
        return []

    def drops_warm_marks(self):  # noqa: ANN201
        return {}, {}

    def refresh_if_changed(self) -> bool:
        return False


def his_state(root: Path) -> Path:
    state = root / "state"
    (state / "positions").mkdir(parents=True)
    (state / "projects").mkdir()
    (state / "positions" / "2026-09-20.jsonl").write_text('{"day": 20}\n', encoding="utf-8")
    (state / "positions" / "2026-10-02.jsonl").write_text('{"line": 1}\n', encoding="utf-8")
    (state / "projects" / "projects.json").write_text('{"projects": []}', encoding="utf-8")
    return state


class TheDoorsFolderTests(unittest.TestCase):
    def test_the_copy_is_beside_the_doors_other_files_and_never_copied_into_itself(self) -> None:
        state = a_folder(self) / "state"
        self.assertEqual(door_folder(state) / "copy", copy_folder(state))
        self.assertEqual("copy", COPY_DIRNAME)
        self.assertIn(("door", "copy"), SKIPPED_FOLDERS)
        self.assertIn(("door", "judged"), SKIPPED_FOLDERS)


class TheKeptCopyTests(unittest.TestCase):
    def a_world(self, root: Path) -> World:
        settings = make_settings(root)
        world = World(settings, state_factory=lambda s: AState(), copy_folder=copy_folder(root / "state"),
                      top_up_seconds=3600)
        self.addCleanup(world.close)
        return world

    def test_a_start_after_a_copied_file_was_deleted_notices_it_and_copies_it_again(self) -> None:
        root = a_folder(self)
        his = his_state(root)
        first = self.a_world(root)
        first.start()
        self.assertTrue(first.wait_ready(10))
        copy = Path(first.settings.storage.state_directory)
        self.assertEqual(copy_folder(his) / "state", copy, "the copy is in the door's own folder, not in Temp")
        self.assertEqual({"kept": 0, "missing": 3, "changed": 0, "tails": 0, "taken away": 0}, first.resumed)
        self.assertEqual(str(os.getpid()), (copy_folder(his) / OWNER_FILE).read_text(encoding="utf-8"))
        first.close()
        self.assertTrue((copy / "positions" / "2026-09-20.jsonl").is_file(), "the copy is kept at the stop")
        self.assertFalse((copy_folder(his) / OWNER_FILE).exists(), "only the owner note goes")
        # Storage Sense - or anything - takes a copied file away while the door is stopped...
        (copy / "positions" / "2026-09-20.jsonl").unlink()
        second = self.a_world(root)
        second.start()
        self.assertTrue(second.wait_ready(10))
        # ...and the next start notices it and copies it again; the others are his as they were.
        self.assertEqual({"kept": 2, "missing": 1, "changed": 0, "tails": 0, "taken away": 0}, second.resumed)
        self.assertEqual('{"day": 20}\n', (copy / "positions" / "2026-09-20.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(1, second.copy.whole_copies, "only the missing one was copied")

    def test_a_file_the_door_wrote_into_is_his_again_and_one_he_no_longer_has_goes(self) -> None:
        root = a_folder(self)
        his = his_state(root)
        first = self.a_world(root)
        first.start()
        first.wait_ready(10)
        first.close()
        copy = copy_folder(his) / "state"
        # A plan re-stamped the copy's projects file; a file only the door made; his day file grew by a line.
        time.sleep(0.05)
        (copy / "projects" / "projects.json").write_text('{"projects": [], "stamped": "by the door"}',
                                                         encoding="utf-8")
        (copy / "projects" / "made-by-the-door.json").write_text("{}", encoding="utf-8")
        with (his / "positions" / "2026-10-02.jsonl").open("a", encoding="utf-8") as day:
            day.write('{"line": 2}\n')
        second = self.a_world(root)
        second.start()
        second.wait_ready(10)
        self.assertEqual({"kept": 1, "missing": 0, "changed": 2, "tails": 1, "taken away": 1}, second.resumed)
        self.assertEqual('{"projects": []}', (copy / "projects" / "projects.json").read_text(encoding="utf-8"))
        self.assertFalse((copy / "projects" / "made-by-the-door.json").exists())
        self.assertEqual('{"line": 1}\n{"line": 2}\n',
                         (copy / "positions" / "2026-10-02.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(1, second.copy.tails, "the day file that only grows took its new tail alone")

    def test_a_copied_file_carries_his_files_own_time(self) -> None:
        root = a_folder(self)
        his = his_state(root)
        source = his / "projects" / "projects.json"
        os.utime(source, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))
        target = a_folder(self) / "copy"
        copier = StateCopy(his, target)
        copier.top_up()
        self.assertEqual(source.stat().st_mtime_ns, (target / "projects" / "projects.json").stat().st_mtime_ns)
        with (his / "positions" / "2026-10-02.jsonl").open("a", encoding="utf-8") as day:
            day.write('{"line": 2}\n')
        os.utime(his / "positions" / "2026-10-02.jsonl", ns=(1_700_000_100_000_000_000, 1_700_000_100_000_000_000))
        copier.top_up()
        self.assertEqual(1, copier.tails)
        self.assertEqual(1_700_000_100_000_000_000,
                         (target / "positions" / "2026-10-02.jsonl").stat().st_mtime_ns, "a tail too")

    def test_a_second_door_refused_its_port_leaves_the_first_ones_copy_alone(self) -> None:
        root = a_folder(self)
        his_state(root)
        first = self.a_world(root)
        first.start()
        first.wait_ready(10)
        owner = copy_folder(root / "state") / OWNER_FILE
        (owner).write_text("424242", encoding="utf-8")            # the first door, as another process
        second = World(make_settings(root), state_factory=lambda s: AState(),
                       copy_folder=copy_folder(root / "state"))
        second.close()                                             # never started: its port was taken
        self.assertEqual("424242", owner.read_text(encoding="utf-8"))
        self.assertTrue((copy_folder(root / "state") / "state" / "projects" / "projects.json").is_file())

    def test_an_older_doors_copy_left_in_temp_is_taken_away(self) -> None:
        import tempfile

        root = a_folder(self)
        his_state(root)
        left = Path(tempfile.mkdtemp(prefix=PREFIX, dir=tempfile.gettempdir()))
        (left / OWNER_FILE).write_text("999999999", encoding="utf-8")     # no such process
        self.addCleanup(shutil.rmtree, left, True)
        world = self.a_world(root)
        world.start()
        world.wait_ready(10)
        self.assertFalse(left.exists())

    def test_the_pipe_still_uses_a_folder_of_the_temporary_folder_and_removes_it(self) -> None:
        root = a_folder(self)
        his_state(root)
        (root / "temp").mkdir()
        world = World(make_settings(root), scratch_root=root / "temp", state_factory=lambda s: AState(),
                      top_up_seconds=3600)
        world.start()
        world.wait_ready(10)
        folder = world.folder
        self.assertTrue(folder.name.startswith(PREFIX))
        self.assertIsNone(world.resumed)
        world.close()
        self.assertFalse(folder.exists())


class TheDoorGetsItsCopyFolderTests(unittest.TestCase):
    def test_run_door_hands_the_world_its_two_folders(self) -> None:
        from compass.mcp import run_door

        root = a_folder(self)
        settings = make_settings(root)
        state = Path(settings.storage.state_directory)
        setup(state)
        data = read_door(state)
        data["port"] = a_free_port()
        (door_folder(state) / "door.json").write_text(json.dumps(data), encoding="utf-8")
        fake = mock.MagicMock(loaded=True)
        fake.warming_said.return_value = ""
        with mock.patch("compass.mcp.World", return_value=fake) as made:
            runner = threading.Thread(target=run_door, args=(settings,), kwargs={"beat_seconds": 0.05})
            runner.start()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and door_module.read_health(state).get("doing") != \
                    "answering questions":
                time.sleep(0.05)
            switch(state, False)
            runner.join(timeout=5)
        self.assertFalse(runner.is_alive())
        self.assertEqual(judged_folder(state), made.call_args.kwargs["kept_days"])
        self.assertEqual(copy_folder(state), made.call_args.kwargs["copy_folder"])


if __name__ == "__main__":
    unittest.main()
