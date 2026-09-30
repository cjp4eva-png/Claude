"""No NAS keeper unless the settings name one, and the health page says so (block 36, section 5; the check of cef1e4f,
Finding 15; his 56).

``storage.keeper_directory`` defaulted to "N:/GW2 Compass/archive": a settings file that named no keeper folder pointed
the keeper at HIS REAL ARCHIVE ON THE NAS (the check's first made playing-PC recorder had such a file; the path guard
refused it before anything ran).  The default is now no keeper.  With none named the recorder keeps nothing on the NAS
and says so once at its start; the health window's "Kept on the NAS" row says "No NAS keeper folder is named in the
settings: nothing is kept on the NAS." in red; and `check`'s nas-keeper contract is not satisfied, and says why.
His own settings file names no keeper folder today: his line comes first at the install (the report says so).
"""

from __future__ import annotations

import json
import logging
import unittest
from pathlib import Path

from compass import health
from compass.everywhere import KEEPER_NONE_NAMED, KEEPER_NONE_NAMED_CHECK, SENTENCES
from gw2api.settings import OPTIONS, settings_from_values
from tests.compass_support import make_settings, temp_root

ROOT = Path(__file__).resolve().parents[1]


def a_recorder(settings):  # noqa: ANN001, ANN201
    from compass.market import MarketRecorder

    recorder = MarketRecorder.__new__(MarketRecorder)
    recorder.settings = settings
    recorder.keeper = None
    recorder.doing = ""
    recorder.log = logging.getLogger("test-no-keeper")
    return recorder


def settings_naming(root: Path, keeper: str | None):  # noqa: ANN201
    """A settings file with every path inside the test's folder; its storage group names ``keeper`` as the keeper
    folder, or - None - does not name one at all."""
    from gw2api.settings import _validate  # noqa: PLC2701 - the loader's own reading of a file

    from tests.compass_support import paths_inside

    raw = paths_inside(root)
    raw["storage"].pop("keeper_directory")
    if keeper is not None:
        raw["storage"]["keeper_directory"] = keeper
    return settings_from_values(_validate(raw, "(test)"), env={}, source="(test)")


class TheDefaultIsNoKeeper(unittest.TestCase):
    def test_settings_naming_no_folder_have_no_keeper(self) -> None:
        self.assertIsNone(next(o for o in OPTIONS if o.path == "storage.keeper_directory").default)
        self.assertEqual("", settings_naming(temp_root(), None).storage.keeper_directory)
        self.assertEqual("", settings_naming(temp_root(), "").storage.keeper_directory)

    def test_settings_naming_a_folder_keep_there_as_before(self) -> None:
        root = temp_root()
        named = settings_naming(root, str(root / "nas-kept")).storage.keeper_directory
        self.assertEqual(str(root / "nas-kept"), named)

    def test_the_example_settings_show_his_line(self) -> None:
        example = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
        self.assertEqual("N:/GW2 Compass/archive", example["storage"]["keeper_directory"])


class TheRecorderSaysSoOnce(unittest.TestCase):
    def test_no_keeper_and_one_line_at_the_start(self) -> None:
        recorder = a_recorder(settings_naming(temp_root(), None))
        with self.assertLogs("test-no-keeper", level="WARNING") as heard:
            self.assertEqual([], recorder._keeper_parts())
        self.assertEqual(1, len(heard.records))
        self.assertIn("no NAS keeper folder is named in the settings", heard.output[0])
        self.assertIn("nothing is kept on the NAS", heard.output[0])
        self.assertIsNone(recorder.keeper)

    def test_the_health_files_row(self) -> None:
        recorder = a_recorder(settings_naming(temp_root(), None))
        said = recorder._keeper_health()
        self.assertEqual({"words": KEEPER_NONE_NAMED, "none_named": True}, said)
        self.assertEqual("No NAS keeper folder is named in the settings: nothing is kept on the NAS.", KEEPER_NONE_NAMED)

    def test_a_named_folder_starts_the_keeper_and_says_nothing_of_the_kind(self) -> None:
        root = temp_root()
        recorder = a_recorder(settings_naming(root, str(root / "nas-kept")))
        with self.assertNoLogs("test-no-keeper", level="WARNING"):
            parts = recorder._keeper_parts()
        self.assertTrue(parts)
        self.assertIsNotNone(recorder.keeper)
        self.assertNotIn("none_named", recorder._keeper_health() or {})


class TheHealthWindowsRow(unittest.TestCase):
    def test_the_sentence_in_red_in_the_rows_own_box(self) -> None:
        cell = health._kept_cell({"keeper": {"words": KEEPER_NONE_NAMED, "none_named": True}})
        self.assertEqual(("kept", "Kept on the NAS", KEEPER_NONE_NAMED), (cell.key, cell.label, cell.value))
        self.assertTrue(cell.problem)

    def test_a_keeper_that_runs_reads_as_before(self) -> None:
        cell = health._kept_cell({"keeper": {"words": "the NAS holds every record up to 11:10", "kept": 12030,
                                             "kept_bytes": 312_700_000, "to": "N:/GW2 Compass/archive"}})
        self.assertEqual("the NAS holds every record up to 11:10", cell.value)
        self.assertFalse(cell.problem)


class TheChecksLine(unittest.TestCase):
    def test_the_words(self) -> None:
        self.assertEqual("no keeper folder is named in the settings - nothing is kept on the NAS",
                         KEEPER_NONE_NAMED_CHECK)
        self.assertIn(KEEPER_NONE_NAMED_CHECK, SENTENCES)
        self.assertIn(KEEPER_NONE_NAMED, SENTENCES)

    def test_the_contract_is_not_satisfied_and_says_why(self) -> None:
        source = (ROOT / "compass" / "cli.py").read_text(encoding="utf-8")
        body = source[source.index('        if name == "nas-keeper" and not str(getattr(settings.storage, '
                                   '"keeper_directory"'):]
        body = body[:body.index("        if name == \"book-levels\"")]
        self.assertIn("mark, line = BAD, KEEPER_NONE_NAMED_CHECK", body)
        self.assertIn('print(f"{mark} {name}: {line}")', source)
        self.assertIn("bad += 0 if mark is OK else 1", source)


if __name__ == "__main__":
    unittest.main()
