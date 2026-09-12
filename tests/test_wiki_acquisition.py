"""The wiki's own words, for the things no structured road explains.

The structured facts answer most questions better than prose does - a vendor
with a price and a waypoint beats a sentence.  Where they answer with thirty
legendary bounties and never once say which map any of them is on, the page's
own Acquisition section does, and that is what this source is for.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.sources.wiki_acquisition import (
    FILENAME,
    MAX_CHARS,
    PROGRESS_FILENAME,
    RECORD_VERSION,
    UNRESOLVED_FILENAME,
    WikiAcquisitionSource,
    flatten_html,
    load_acquisition_text,
    tidy,
)

from tests.compass_support import temp_root

#: Elegy Mosaic's section, in miniature: ten chests first, and the one sentence
#: that says what to go and do a long way after them.
A_SECTION = (
    "Acquisition. Contained in. Corrupted Facet Elegy Mosaic ( guaranteed ); "
    "Queen Ishraa Elegy Mosaic ( guaranteed ); Superior Buried Treasure ( chance ). "
    "Rewarded by. Legendary bounty targets award: 4-6 commonly, 10-15 uncommonly. "
    "Completing any of the following events : Defeat the Legendary bounty."
)


class ReadingTheSectionTests(unittest.TestCase):
    def test_the_heading_is_not_repeated_back(self) -> None:
        said = flatten_html("<h2>Acquisition</h2><p>Sold by Dugan.</p>")
        self.assertTrue(said.startswith("Sold by"), said)

    def test_list_items_read_as_a_person_reads_them(self) -> None:
        said = flatten_html("<ul><li>one</li><li>two</li><li>three</li></ul>")
        self.assertEqual("one; two; three", said)

    def test_enough_of_the_section_is_kept_to_reach_the_instruction(self) -> None:
        # Six hundred characters kept the chests and threw away the bounties.
        self.assertGreaterEqual(MAX_CHARS, 2_400,
                                "Elegy Mosaic's own section is 2,388 characters long")


class WhatHeDoesComesFirstTests(unittest.TestCase):
    """A chest he has never seen is a fact; a bounty is an instruction."""

    def test_the_activity_leads_even_when_the_page_buries_it(self) -> None:
        said = tidy(A_SECTION)
        self.assertTrue(said.startswith("Rewarded by"), said[:80])
        self.assertLess(said.index("Legendary bounty"), said.index("Queen Ishraa"),
                        "what to go and do comes before what it drops out of")

    def test_the_containers_are_still_there_afterwards(self) -> None:
        said = tidy(A_SECTION)
        self.assertIn("Queen Ishraa Elegy Mosaic", said, "nothing is thrown away, only reordered")

    def test_a_page_with_no_activity_is_left_as_it_was(self) -> None:
        plain = "Sold by Dugan in World versus World."
        self.assertEqual(plain.rstrip("."), tidy(plain))

    def test_a_table_heading_is_not_a_sentence(self) -> None:
        self.assertNotIn("Output qty", tidy("Source. Output qty. Ingredients. 1. Mystic Coin"))


class NotAskingForWhatIsAlreadyOnDiskTests(unittest.TestCase):
    """Progress lives in staging, and every adoption clears staging.

    Without a seed, adding eight names to the list costs the whole pull again:
    three thousand pages and an hour and a half of the wiki's time to fetch what
    is already on disk.
    """

    def a_live_copy(self, root: Path, *, version: str = RECORD_VERSION,
                    pages: int = 3) -> Path:
        path = root / FILENAME
        header = {"_compass": {"kind": "wiki-acquisition", "endpoint": "MediaWiki parse",
                               "fetched_at": "2026-09-12T00:00:00+00:00", "source": "gw2_wiki",
                               "confidence": "estimated", "request_id": "r" * 32,
                               "record_version": version, "missing_ids": ["Nothing Here"]}}
        lines = [json.dumps(header)]
        lines += [json.dumps({"page": f"Page {i}", "section": "Acquisition",
                              "text": f"Sold by vendor {i}."}) for i in range(pages)]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_the_pages_already_read_are_taken_from_the_copy_in_use(self) -> None:
        root = Path(temp_root())
        live = self.a_live_copy(root)
        staging = root / "staging"
        staging.mkdir()
        taken = WikiAcquisitionSource().seed_from(live, staging)
        self.assertEqual(4, taken, "three pages with words, and the one that answered with none")
        done = json.loads((staging / PROGRESS_FILENAME).read_text(encoding="utf-8"))["done"]
        self.assertIn("Page 0", done)
        self.assertIn("Nothing Here", done, "a page that answered with nothing is not asked again")

    def test_a_copy_kept_under_the_old_rule_is_not_credited(self) -> None:
        # It holds six hundred characters a page where this code keeps three
        # thousand; crediting it would leave every page short for good.
        root = Path(temp_root())
        live = self.a_live_copy(root, version="1")
        staging = root / "staging"
        staging.mkdir()
        self.assertEqual(0, WikiAcquisitionSource().seed_from(live, staging))

    def test_a_missing_copy_is_not_an_error(self) -> None:
        root = Path(temp_root())
        staging = root / "staging"
        staging.mkdir()
        self.assertEqual(0, WikiAcquisitionSource().seed_from(root / FILENAME, staging))


class WhichPagesToAskAboutTests(unittest.TestCase):
    def test_both_lists_the_walk_writes_are_read(self) -> None:
        root = Path(temp_root())
        state = root / "state" / "projects"
        state.mkdir(parents=True)
        (state / UNRESOLVED_FILENAME).write_text(json.dumps({
            "unresolved": [{"what": "Slumbering Conflux"}],
            "earned": ["Elegy Mosaic"],
        }), encoding="utf-8")

        class Settings:
            class storage:
                state_directory = str(root / "state")

        wanted = WikiAcquisitionSource().pages_to_read(Settings())
        self.assertIn("Slumbering Conflux", wanted, "a dead end")
        self.assertIn("Elegy Mosaic", wanted, "a step whose only road is something he goes and does")


class ReadingItBackTests(unittest.TestCase):
    def test_the_stored_section_comes_back_tidied(self) -> None:
        root = Path(temp_root())
        folder = root / WikiAcquisitionSource.name
        folder.mkdir(parents=True)
        header = {"_compass": {"kind": "wiki-acquisition", "endpoint": "MediaWiki parse",
                               "fetched_at": "2026-09-12T00:00:00+00:00", "source": "gw2_wiki",
                               "confidence": "estimated", "request_id": "r" * 32}}
        (folder / FILENAME).write_text(
            json.dumps(header) + "\n"
            + json.dumps({"page": "Elegy Mosaic", "section": "Acquisition", "text": A_SECTION})
            + "\n", encoding="utf-8")
        found = load_acquisition_text(root)
        self.assertTrue(found["Elegy Mosaic"].startswith("Rewarded by"))


if __name__ == "__main__":                      # pragma: no cover
    unittest.main()
