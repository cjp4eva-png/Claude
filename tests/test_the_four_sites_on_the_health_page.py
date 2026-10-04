"""The health page and the status command say the four sites (block 49, section 5).

The refresh row's rotations line: "rotations: Snow Crows 154 builds (142 read), aw2.help 73 (n read), GuildJen n (n
read), MetaBattle n (n read); read with the reference data at a game update; last read <date>, build <n>" (the
design's words); `rotations status --lists`: every pick list in the groups the add-on draws, each entry's words.  The
window lists the builds nowhere (no tab or box of it does): the command and the health page are where they are said.
On made files (never a site's own text).
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass import health
from compass.everywhere import SITE_COUNTS, SITE_COUNTS_FIRST, SITE_NOT_READ_YET
from compass.rotations import builds_path
from compass.rotations.status import groups, lines, sites_counts

from tests.compass_support import make_settings, temp_root


class TheRowAndTheCommand(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        self.reference = Path(self.settings.reference.directory)
        (self.reference / "rotations").mkdir(parents=True, exist_ok=True)
        (self.reference / "manifest.json").write_text(json.dumps({"sources": {"snowcrows-rotations": {
            "name": "snowcrows-rotations", "adopted_at": "2026-10-04T12:00:00+00:00", "game_build": 208039}}}),
            encoding="utf-8")

    def write(self, by_site: dict | None) -> None:
        choices = [
            {"slug": "a", "name": "Made A", "site": "aw2.help", "low_intensity": True, "specialisation": "Daredevil",
             "ready": True, "words": "Made A · aw2.help · 2026-01-02, Balance: 2026-01 · 20 apm"},
            {"slug": "b", "name": "Made B", "site": "Snow Crows", "low_intensity": False, "specialisation": "Antiquary",
             "ready": True, "words": "Made B · Snow Crows · Updated Jan 02, 2026, Raids - January 2026 Balance"},
            {"slug": "c", "name": "Made C", "site": "GuildJen", "low_intensity": False, "specialisation": "Antiquary",
             "ready": False, "words": "Made C · GuildJen · Updated: Jan 2, 2026 · no rotation Compass can read"},
            {"slug": "d", "name": "Made D", "site": "MetaBattle", "low_intensity": False, "specialisation": "Thief",
             "ready": True, "words": "Made D · MetaBattle"}]
        wvw = [{"slug": "e", "name": "Made E", "site": "MetaBattle", "specialisation": "Deadeye", "ready": True,
                "words": "Made E · MetaBattle · last updated on January 02, 2026"}]
        said = {"game_build": 208039, "made_at": "2026-10-04T12:00:00+00:00", "builds": {},
                "counts": {"builds": 1, "read": 1, "cannot be read": 0, "not read yet": 0},
                "characters": [{"character": "Made Thief", "profession": "Thief", "choices": choices,
                                "choices_wvw": wvw, "matched": None, "sentence": "made"}],
                "list": {"rows": 188}}
        if by_site is not None:
            said["counts_by_site"] = by_site
        builds_path(self.reference).write_text(json.dumps(said), encoding="utf-8")

    def test_the_row_in_the_designs_words(self) -> None:
        self.write({"Snow Crows": {"builds": 154, "read": 142}, "aw2.help": {"builds": 73, "read": 61},
                    "GuildJen": {"builds": 276, "read": 150}, "MetaBattle": {"builds": 333, "read": 280}})
        self.assertEqual("rotations: Snow Crows 154 builds (142 read), aw2.help 73 (61 read), GuildJen 276 (150 read), "
                         "MetaBattle 333 (280 read); read with the reference data at a game update; last read "
                         "4 October, build 208039", health._rotations_words(self.settings))

    def test_a_site_not_read_yet_and_one_read_but_not_yet_in_the_lists(self) -> None:
        self.write({"Snow Crows": {"builds": 154, "read": 142}})
        (self.reference / "rotations" / "aw2.json").write_text(json.dumps({"counts": {"builds": 73, "read": 61}}),
                                                               encoding="utf-8")
        self.assertTrue(health._rotations_words(self.settings).startswith(
            "rotations: Snow Crows 154 builds (142 read), aw2.help 73 (61 read), GuildJen not read yet, MetaBattle not "
            "read yet; "))

    def test_a_copy_of_before_says_the_snow_crows_count(self) -> None:
        self.write(None)
        self.assertTrue(health._rotations_words(self.settings).startswith("rotations: 1 build, 1 read, 0 cannot be read; "))

    def test_the_sentences(self) -> None:
        self.assertEqual("Snow Crows 2 builds (1 read)", SITE_COUNTS_FIRST.format(site="Snow Crows", builds=2, read=1))
        self.assertEqual("aw2.help 1,073 (1 read)", SITE_COUNTS.format(site="aw2.help", builds=1073, read=1))
        self.assertEqual("GuildJen not read yet", SITE_NOT_READ_YET.format(site="GuildJen"))
        self.assertEqual("rotations: Snow Crows not read yet, aw2.help not read yet, GuildJen not read yet, MetaBattle "
                         "not read yet", sites_counts({}))

    def test_the_status_command_lists_the_groups_and_words(self) -> None:
        self.write({"Snow Crows": {"builds": 1, "read": 1}})
        said = list(lines(self.reference, lists=True))
        at = said.index("    low intensity")
        self.assertEqual(["    low intensity", "      Made A · aw2.help · 2026-01-02, Balance: 2026-01 · 20 apm",
                          "    Antiquary", "      Made B · Snow Crows · Updated Jan 02, 2026, Raids - January 2026 Balance",
                          "      Made C · GuildJen · Updated: Jan 2, 2026 · no rotation Compass can read",
                          "    Thief", "      Made D · MetaBattle",
                          "    WvW", "      Made E · MetaBattle · last updated on January 02, 2026"], said[at:at + 9])
        self.assertIn("  Made Thief: no pick yet - 4 builds to pick from, 1 WvW build apart, Made A · aw2.help · "
                      "2026-01-02, Balance: 2026-01 · 20 apm first (made)", said)
        self.assertEqual([("low intensity", 1), ("Antiquary", 2)],
                         [(h, len(e)) for h, e in groups([{"low_intensity": True}, {"specialisation": "Antiquary"},
                                                          {"specialisation": "Antiquary"}])])


if __name__ == "__main__":
    unittest.main()
