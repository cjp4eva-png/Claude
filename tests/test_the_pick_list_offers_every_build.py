"""The pick list offers every build of the profession (block 49, section 3; THE list items 197 and 198; his 337).

"to be consistent it show be low intensity builds and then then specialisations in no particular order, just be
consistent. 'name, site, updated workds, apm if there is any'" - on made builds of the four sites (never a site's own
text): the low intensity builds first, the specialisations alphabetically with the core profession's last, the sites
in a fixed order within each, the WvW builds apart, each entry's words, the likeliest across the four sites, and the
pick lists made again when another site's copy changes.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.everywhere import NO_ROTATION_COMPASS_CAN_READ, choice_words
from compass.http import HttpClient
from compass.pipeline import ReferenceStore
from compass.rotations import builds_path, match
from compass.rotations.skills import Reference
from compass.rotations.source import Puller, SnowCrowsRotationsSource

from tests.compass_support import make_settings, temp_root
from tests.test_rotations import REFERENCE, SLUG, FakeSites, antiquary_record, deadeye_record, parsed


def made(site: str, slug: str, spec: str, *, mode: str = "raid", li: bool = False, updated: str = "",
         apm: str = "", ready: bool = True, weapons: list | None = None, name: str = "") -> dict:
    """A made build of another site, as its copy keeps it (compass.rotations.sites.entry)."""
    return {"slug": slug, "site": site, "name": name or f"Made {slug}", "mode": mode, "modes": [mode],
            "profession": "thief", "specialisation": spec, "low_intensity": li, "updated": updated,
            "apm": int(apm) if apm.isdigit() else None, "apm_words": apm, "url": f"https://made.example/{slug}",
            "weapons": weapons or [], "file": f"thief/{slug}.json" if ready else None,
            "says": "" if ready else f"{NO_ROTATION_COMPASS_CAN_READ}: made", "kind": "priority" if ready else "",
            "rank": 1}


OTHERS = [
    made("aw2.help", "aw2-made-li", "Daredevil", li=True, updated="2026-01-02, Balance: 2026-01", apm="20"),
    made("MetaBattle", "metabattle-made-li", "Specter", li=True, updated="last updated on January 02, 2026"),
    made("GuildJen", "guildjen-made-ant", "Antiquary", updated="Updated: Jan 2, 2026", ready=False),
    made("MetaBattle", "metabattle-made-ant", "Antiquary", updated="last updated on January 03, 2026",
         weapons=[["Spear"]], name="Antiquary - Made Condi DPS"),
    made("aw2.help", "aw2-made-core", "Thief"),
    made("MetaBattle", "metabattle-made-wvw", "Deadeye", mode="wvw"),
    made("GuildJen", "guildjen-made-wvw", "Antiquary", mode="wvw"),
]


class TheOrder(unittest.TestCase):
    def setUp(self) -> None:
        _, _, _, self.rows = parsed()
        self.antiquary, self.deadeye = match.match([antiquary_record(), deadeye_record()], self.rows,
                                                   Reference(REFERENCE), others=OTHERS)

    def test_low_intensity_first_then_the_specialisations_core_last_sites_in_order(self) -> None:
        choices = self.antiquary["choices"]
        slugs = [c["slug"] for c in choices]
        self.assertEqual(["aw2-made-li", "metabattle-made-li"], slugs[:2], "the low intensity builds first, any site")
        specs = [c["specialisation"] for c in choices[2:]]
        self.assertEqual(sorted(specs, key=lambda s: (s == "Thief", s)), specs,
                         "then the specialisations alphabetically, the core profession's last")
        self.assertEqual("aw2-made-core", slugs[-1])
        antiquaries = [c for c in choices if c["specialisation"] == "Antiquary"]
        sites = [c["site"] for c in antiquaries]
        order = ("Snow Crows", "MetaBattle", "GuildJen", "aw2.help")
        self.assertEqual(sorted(sites, key=order.index), sites, "within a specialisation the sites in a fixed order")
        self.assertEqual(SLUG, antiquaries[0]["slug"], "the likeliest first within its own")

    def test_the_wvw_builds_apart(self) -> None:
        self.assertEqual(["guildjen-made-wvw", "metabattle-made-wvw"],
                         [c["slug"] for c in self.antiquary["choices_wvw"]], "Antiquary before Deadeye")
        self.assertFalse({"guildjen-made-wvw", "metabattle-made-wvw"} & {c["slug"] for c in self.antiquary["choices"]})

    def test_the_likeliest_across_the_four_sites(self) -> None:
        self.assertEqual(SLUG, self.antiquary["matched"]["slug"], "Snow Crows' benchmark build agrees with his gear")
        alone = match.match([antiquary_record()], [], Reference(REFERENCE), others=OTHERS)[0]
        self.assertEqual("metabattle-made-ant", alone["matched"]["slug"],
                         "another site's build his bar matches (spear, condition) when Snow Crows has none")
        self.assertIsNone(self.deadeye["matched"])

    def test_snow_crows_benchmark_build_stays_the_likeliest(self) -> None:
        """Kept as today: another site's build his bar matches - named its own way, no boon word in "[aDPS]" - never
        takes the place of the Snow Crows benchmark build his bar matched before."""
        other = made("aw2.help", "aw2-made-spear", "Antiquary", weapons=[["Spear"]], name="Made Spear [aDPS]")
        said = match.match([antiquary_record()], self.rows, Reference(REFERENCE), others=OTHERS + [other])[0]
        self.assertEqual(SLUG, said["matched"]["slug"])

    def test_his_pick_among_the_wvw_builds(self) -> None:
        picked = match.match([antiquary_record()], self.rows, Reference(REFERENCE),
                             {"Seianyx": "guildjen-made-wvw"}, others=OTHERS)[0]
        self.assertEqual("guildjen-made-wvw", picked["pick"])

    def test_the_words_of_an_entry(self) -> None:
        self.assertEqual("Made aw2-made-li · aw2.help · 2026-01-02, Balance: 2026-01 · 20 apm",
                         choice_words("Made aw2-made-li", "aw2.help", "2026-01-02, Balance: 2026-01", "20"))
        self.assertEqual("Made x · GuildJen · Updated: Jan 2, 2026 · no rotation Compass can read",
                         choice_words("Made x", "GuildJen", "Updated: Jan 2, 2026", None, readable=False))
        self.assertEqual("Made y · MetaBattle", choice_words("Made y", "MetaBattle", "", None))


class ThePassOffersEveryBuild(unittest.TestCase):
    """Snow Crows' pass makes the pick lists of the four sites: each entry's words, its readiness and its reason; the
    lists made again (no request) when another site's copy changes."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.settings = make_settings(self.root)
        reference = Path(self.settings.reference.directory)
        for part in ("api-skills", "api-professions", "api-specializations", "api-items", "api-itemstats"):
            (reference / part).mkdir(parents=True, exist_ok=True)
            for f in (REFERENCE / part).iterdir():
                (reference / part / f.name).write_bytes(f.read_bytes())
        self.reference = reference
        self.sites = FakeSites()
        self.write_site("metabattle", "2026-10-01T00:00:00+00:00")

    def write_site(self, name: str, made_at: str) -> None:
        folder = self.reference / "rotations"
        folder.mkdir(parents=True, exist_ok=True)
        builds = {b["slug"]: b for b in OTHERS if b["site"] == "MetaBattle"}
        (folder / f"{name}.json").write_text(json.dumps({"site": "MetaBattle", "made_at": made_at, "builds": builds,
                                                         "counts": {}}), encoding="utf-8")

    def store(self, build: int) -> ReferenceStore:
        http = HttpClient(transport=self.sites, throttle_seconds=0.0, max_attempts=1)
        source = SnowCrowsRotationsSource(puller=Puller(self.reference / "rotations" / "requests.log", http=http,
                                                        sleep=lambda s: None), only={SLUG},
                                          addon_dir=self.root / "no-add-on",
                                          characters_of=lambda: ([antiquary_record()], "t", "x.jsonl.gz"))
        store = ReferenceStore(self.settings, [source])
        store.note_game_build(build)
        return store

    def test_every_entry_with_its_words_and_the_lists_made_again_when_a_site_changes(self) -> None:
        self.assertEqual("adopted", self.store(207970).refresh("snowcrows-rotations").action)
        said = json.loads(builds_path(self.reference).read_text(encoding="utf-8"))
        entry = said["characters"][0]
        by_slug = {c["slug"]: c for c in entry["choices"] + entry["choices_wvw"]}
        mb = by_slug["metabattle-made-ant"]
        self.assertEqual((True, "", "Antiquary - Made Condi DPS · MetaBattle · last updated on January 03, 2026"),
                         (mb["ready"], mb["says"], mb["words"]))
        spear = by_slug[SLUG]
        self.assertTrue(spear["ready"])
        self.assertTrue(spear["words"].startswith("Condition Antiquary - Spear · Snow Crows"), spear["words"])
        other = next(c for c in entry["choices"] if c["site"] == "Snow Crows" and not c["ready"])
        self.assertTrue(other["words"].endswith(" · no rotation Compass can read"), other["words"])
        self.assertTrue(other["says"], "never silent")
        self.assertEqual(["metabattle-made-wvw"], [c["slug"] for c in entry["choices_wvw"]])
        self.assertEqual({"builds": 3, "read": 3}, said["counts_by_site"]["MetaBattle"])
        self.assertEqual({"MetaBattle": "2026-10-01T00:00:00+00:00"}, said["sites"])
        asked = len(self.sites.asked)
        # The same game build: not due - until the other site's copy changes; then made again with no request.
        self.assertFalse(self.store(207970).is_due("snowcrows-rotations")[0])
        self.write_site("metabattle", "2026-10-02T00:00:00+00:00")
        store = self.store(207970)
        self.assertEqual((True, "the build sites' copies changed: MetaBattle"), store.is_due("snowcrows-rotations"))
        store.refresh("snowcrows-rotations")
        self.assertEqual(asked, len(self.sites.asked), "no request")


if __name__ == "__main__":
    unittest.main()
