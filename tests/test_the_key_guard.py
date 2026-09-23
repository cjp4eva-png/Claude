"""No part of his API key in any tracked file (block 15, section 1a; list item 93).

Commit ea4a2b5 wrote the first 36 characters of his real key into
tests/test_plan_check_settings.py as a made-up settings file's key, where it sat
for six days and one push.  The guard reads the real key at that moment, never
writes or prints it, and fails the hook and ``check`` on any 12-character window
of it in a tracked file - naming the file and the line, never the key.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from compass import keyguard
from tests.compass_support import temp_root

HOOK = Path(__file__).resolve().parent.parent / ".githooks" / "pre-commit"
#: A key of the API's own shape that is nobody's, for these tests only.
FAKE = "A1B2C3D4-E5F6-4A7B-8C9D-0E1F2A3B4C5D6E7F8A9B-0C1D-4E2F-8A3B-9F8E7D6C5B4A"
#: The shape every key has: 8-4-4-4-20-4-4-4-12, hexadecimal, 72 characters.
SHAPE = re.compile(r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{20}"
                   r"-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")


class TheWindowsTests(unittest.TestCase):
    def test_a_key_gives_every_twelve_character_window(self) -> None:
        found = keyguard.windows(FAKE)
        self.assertEqual(len(FAKE) - keyguard.WINDOW + 1, len(found))
        self.assertTrue(all(len(one) == keyguard.WINDOW for one in found))
        self.assertEqual(FAKE[:12].encode(), found[0])
        self.assertEqual(FAKE[-12:].encode(), found[-1])

    def test_less_than_a_window_is_nothing_to_look_for(self) -> None:
        self.assertEqual([], keyguard.windows("short"))
        self.assertEqual([], keyguard.windows(""))


class TheScanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        (self.root / "clean.py").write_text("api_key = None\n", encoding="utf-8")
        (self.root / "dirty.py").write_text("first\nsecond\nkey = '" + FAKE[20:32] + "'\nlast\n",
                                            encoding="utf-8")
        (self.root / "picture.bin").write_bytes(bytes(range(256)) * 4)
        (self.root / "whole.txt").write_text("\n\n\n\n" + FAKE + "\n", encoding="utf-8")

    def files(self) -> list[Path]:
        return [self.root / name for name in ("clean.py", "dirty.py", "picture.bin", "whole.txt")]

    def test_a_window_of_the_key_is_found_with_its_line(self) -> None:
        self.assertEqual([("dirty.py", 3), ("whole.txt", 5)],
                         keyguard.hits(self.files(), [FAKE], root=self.root))

    def test_a_clean_tree_finds_nothing(self) -> None:
        self.assertEqual([], keyguard.hits([self.root / "clean.py", self.root / "picture.bin"], [FAKE]))

    def test_no_key_finds_nothing(self) -> None:
        self.assertEqual([], keyguard.hits(self.files(), []))

    def test_a_file_that_cannot_be_read_is_skipped(self) -> None:
        self.assertEqual([("dirty.py", 3)],
                         keyguard.hits([self.root / "missing.py", self.root / "dirty.py"], [FAKE], root=self.root))


class TheGuardsOwnLineTests(unittest.TestCase):
    def test_with_no_key_it_says_so_and_passes(self) -> None:
        ok, said = keyguard.guard(keys=[])
        self.assertTrue(ok)
        self.assertEqual(keyguard.NO_KEY, said)

    def test_outside_a_checkout_it_says_so_and_passes(self) -> None:
        ok, said = keyguard.guard(keys=[FAKE], root=temp_root() / "nowhere")
        self.assertTrue(ok)
        self.assertEqual(keyguard.NOT_A_CHECKOUT, said)

    def test_a_hit_names_the_file_and_the_line_and_never_the_key(self) -> None:
        root = temp_root()
        (root / "notes.md").write_text("one\ntwo " + FAKE[:12] + "\n", encoding="utf-8")
        original = keyguard.tracked_files
        keyguard.tracked_files = lambda where: [root / "notes.md"]
        try:
            ok, said = keyguard.guard(keys=[FAKE], root=root)
        finally:
            keyguard.tracked_files = original
        self.assertFalse(ok)
        self.assertEqual(keyguard.HIT.format(where="notes.md line 2"), said)
        self.assertNotIn(FAKE, said)
        self.assertFalse(any(piece.decode() in said for piece in keyguard.windows(FAKE)))

    def test_a_clean_checkout_counts_its_files(self) -> None:
        root = temp_root()
        (root / "a.py").write_text("nothing here\n", encoding="utf-8")
        original = keyguard.tracked_files
        keyguard.tracked_files = lambda where: [root / "a.py"]
        try:
            ok, said = keyguard.guard(keys=[FAKE], root=root)
        finally:
            keyguard.tracked_files = original
        self.assertTrue(ok)
        self.assertEqual(keyguard.CLEAN.format(files=1), said)


class WhereItRunsTests(unittest.TestCase):
    def test_the_hook_runs_it_first_on_every_commit(self) -> None:
        said = HOOK.read_text(encoding="utf-8")
        self.assertIn("python tools/key_guard.py || exit 1", said)
        self.assertLess(said.index("tools/key_guard.py"), said.index("TOUCHES="),
                        "before the plan check decides whether this commit touches the plan")

    def test_check_prints_its_line(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "compass" / "cli.py").read_text(encoding="utf-8")
        self.assertIn("from .keyguard import guard as key_guard", source)
        self.assertIn("clean, said = key_guard(args.config)", source)

    def test_the_made_up_settings_key_has_the_shape_and_is_nobodys(self) -> None:
        from tests.test_plan_check_settings import his_config
        import json

        root = temp_root()
        raw = json.loads(his_config(root).read_text(encoding="utf-8"))
        key = raw["api_key"]
        self.assertEqual(72, len(key))
        self.assertRegex(key, SHAPE)
        self.assertEqual(set("0-48"), set(key), "made of nothing anybody was issued")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
