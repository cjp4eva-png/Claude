"""(Step 6, block 4, sections 1.1 and 1.2) His recipes file travels, line by line.

``recipes/you-told-me.jsonl`` is a record file like block 3's seven, with one
difference: it is appended to and never rewritten.  Every line carries an id, when
it changed and the machine that changed it; a viewer journals each new line; the
recording PC appends the lines it has not got; and the published master brings its
lines back to every viewer the same way.  Union by id, both ways.

And a viewer that arrives on this version with records of its own keeps them: it
gives them ids stamped with its own file's time, and the master merges into them.
"""

from __future__ import annotations

import datetime as _dt
import json
import unittest
from pathlib import Path
from unittest import mock

from compass import peers, records
from compass.recipes import (MATCHED_THE_RECIPE, MYSTIC_FORGE, YOU_TOLD_ME, Input, RecipeBook,
                             forged_at, matched_forges)

from tests.test_the_two_pcs_merge import TwoPCs, at, clock


def a_recipe(book: RecipeBook, name: str = "Gift of Darkness", item_id: int = 900,
             *, source: str = YOU_TOLD_ME, seen_at: str = "", now: _dt.datetime | None = None):
    return book.add(output_item_id=item_id, output=name,
                    inputs=[Input(101, "Pile of Crystalline Dust", 250),
                            Input(102, "Mystic Runestone", 250)],
                    where=MYSTIC_FORGE, source=source, seen_at=seen_at, now=now)


def lines_of(path: Path) -> list[dict]:
    return records.read_payload(path, "recipes").get("lines") or []


class OneLineAtATime(TwoPCs):
    """What a line looks like, and that the file is only ever added to."""

    def b_recipes(self) -> Path:
        return records.KINDS["recipes"].path(self.b_state)

    def a_recipes(self) -> Path:
        return records.KINDS["recipes"].path(self.a_state)

    def test_a_line_carries_an_id_the_time_and_the_machine(self) -> None:
        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.b_state), now=at(1))
        rows = lines_of(self.b_recipes())
        self.assertEqual(1, len(rows), rows)
        self.assertTrue(rows[0]["id"])
        self.assertEqual(at(1).isoformat(), rows[0]["changed_at"])
        self.assertEqual("CHINO-DESKTOP", rows[0]["changed_on"])
        self.assertEqual("Gift of Darkness", rows[0]["output"])

    def test_the_file_is_appended_to_and_never_rewritten(self) -> None:
        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.b_state), now=at(1))
        before = self.b_recipes().read_bytes()
        with self.as_b(), mock.patch.object(records, "_now", clock(2)):
            a_recipe(RecipeBook.load(self.b_state), "Gift of Battle", 901, now=at(2))
        after = self.b_recipes().read_bytes()
        self.assertTrue(after.startswith(before), "the lines already there are untouched")
        self.assertEqual(2, len(lines_of(self.b_recipes())))

    def test_the_heading_is_written_once_and_is_not_a_record(self) -> None:
        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.b_state), now=at(1))
            a_recipe(RecipeBook.load(self.b_state), "Gift of Battle", 901, now=at(1))
        text = self.b_recipes().read_text(encoding="utf-8").splitlines()
        self.assertEqual(3, len(text))
        self.assertEqual({"what"}, set(json.loads(text[0])))
        self.assertEqual(2, len(lines_of(self.b_recipes())))

    def test_a_half_written_last_line_is_left_out_rather_than_stopping_the_read(self) -> None:
        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.b_state), now=at(1))
        with self.b_recipes().open("a", encoding="utf-8") as out:
            out.write('{"kind": "recipe", "output_item')
        self.assertEqual(1, len(lines_of(self.b_recipes())))
        self.assertEqual(1, len(RecipeBook.load(self.b_state).recipes))


class ItReachesTheOtherPC(OneLineAtATime):
    """A recipe told on the viewer, and one told on the recording PC."""

    def test_the_line_is_journalled_and_the_merge_appends_it(self) -> None:
        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.b_state), now=at(1))
        line = records.read_journal(records.journal_path(self.settings))[-1]
        self.assertEqual("recipes", line["kind"])
        self.assertEqual("recipes/you-told-me.jsonl", line["file"])
        self.assertEqual("CHINO-DESKTOP", line["changed_on"])
        self.refresh_b(minutes=2)                     # publishes the journal to the mirror
        self.merge_on_a(minutes=3)
        rows = lines_of(self.a_recipes())
        self.assertEqual(["Gift of Darkness"], [r["output"] for r in rows])
        self.assertEqual("CHINO-DESKTOP", rows[0]["changed_on"], "and it says whose it is")

    def test_the_same_line_arriving_twice_is_one_line(self) -> None:
        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.b_state), now=at(1))
        self.refresh_b(minutes=2)
        self.merge_on_a(minutes=3)
        self.merge_on_a(minutes=4)                    # the same journal, read again
        self.assertEqual(1, len(lines_of(self.a_recipes())), "union by id")

    def test_the_published_master_brings_the_recording_pcs_lines_back(self) -> None:
        with self.as_a(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.a_state), "Gift of Janthir Wanderlust", 902, now=at(1))
        self.publish_owner()
        self.refresh_b(minutes=2)
        rows = lines_of(self.b_recipes())
        self.assertEqual(["Gift of Janthir Wanderlust"], [r["output"] for r in rows])
        self.assertEqual("DEDICATED-PC", rows[0]["changed_on"])

    def test_both_pcs_lines_end_up_on_both(self) -> None:
        with self.as_a(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.a_state), "Gift of Janthir Wanderlust", 902, now=at(1))
        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.b_state), now=at(1))
        self.refresh_b(minutes=2)
        self.merge_on_a(minutes=3)
        self.publish_owner()
        self.refresh_b(minutes=4)
        self.assertEqual({"Gift of Darkness", "Gift of Janthir Wanderlust"},
                         {r["output"] for r in lines_of(self.a_recipes())})
        self.assertEqual({"Gift of Darkness", "Gift of Janthir Wanderlust"},
                         {r["output"] for r in lines_of(self.b_recipes())})

    def test_the_merge_says_what_it_took_in_his_words(self) -> None:
        from tests.test_the_viewer import Heard

        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            a_recipe(RecipeBook.load(self.b_state), now=at(1))
        self.refresh_b(minutes=2)
        heard = Heard()
        self.merge_on_a(minutes=3, log=heard)
        said = " ".join(heard.lines)
        self.assertIn("recipe Gift of Darkness", said)
        self.assertIn("CHINO-DESKTOP", said)


class AFileFromBeforeIdsExisted(TwoPCs):
    """Lines written before any of this: they get ids and keep their own times."""

    def old_file(self, state: Path) -> Path:
        path = records.KINDS["recipes"].path(state)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"what": "Recipes you told Compass yourself."}) + "\n"
            + json.dumps({"kind": "recipe", "output_item_id": 900, "output": "Gift of Darkness",
                          "output_count": 1, "where": MYSTIC_FORGE, "source": YOU_TOLD_ME,
                          "recorded_at": "2026-07-04T10:00:00+00:00", "seen_at": "",
                          "inputs": [{"item_id": 101, "name": "Pile of Crystalline Dust",
                                      "quantity": 250}]}) + "\n",
            encoding="utf-8")
        return path

    def test_each_line_keeps_the_time_it_was_written_not_today(self) -> None:
        path = self.old_file(self.b_state)
        with self.as_b(), mock.patch.object(records, "_now", clock(5)):
            given = records.give_ids(self.settings)
        self.assertEqual(1, given.get("recipes"))
        row = lines_of(path)[0]
        self.assertTrue(row["id"])
        self.assertEqual("2026-07-04T10:00:00+00:00", row["changed_at"],
                         "a recipe from July does not arrive stamped today")
        self.assertEqual("CHINO-DESKTOP", row["changed_on"])

    def test_the_file_as_it_was_is_kept_beside_it(self) -> None:
        path = self.old_file(self.b_state)
        with self.as_b(), mock.patch.object(records, "_now", clock(5)):
            records.give_ids(self.settings)
        kept = Path(str(path) + records.BEFORE_IDS)
        self.assertIn("Gift of Darkness", kept.read_text(encoding="utf-8"))
        self.assertNotIn('"id"', kept.read_text(encoding="utf-8"))


class AViewerOnAnOlderVersion(TwoPCs):
    """Block 4, section 1.2: nothing of a viewer's is ever replaced."""

    def setUp(self) -> None:
        super().setUp()
        from compass.viewer import TOOK_THE_MASTER, _notes

        # As if this PC had never been through it: the note is not there.
        note = _notes(self.settings) / TOOK_THE_MASTER
        if note.exists():
            note.unlink()

    def test_it_keeps_its_own_recipes_and_its_own_answers_and_takes_his_too(self) -> None:
        from compass.projects.model import Project, ProjectStore
        from compass.viewer import keep_our_own_records

        # This PC's own, written on the older version: no ids anywhere.
        path = records.KINDS["recipes"].path(self.b_state)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "recipe", "output_item_id": 903, "output": "Gift of Mine",
                                    "output_count": 1, "where": MYSTIC_FORGE, "source": YOU_TOLD_ME,
                                    "recorded_at": "2026-08-01T09:00:00+00:00",
                                    "inputs": [{"item_id": 101, "name": "Pile of Crystalline Dust",
                                                "quantity": 10}]}) + "\n", encoding="utf-8")
        mine = records.KINDS["projects"].path(self.b_state)
        mine.write_text(json.dumps({"projects": [{"name": "made on CHINO-DESKTOP", "kind": "item"}]}),
                        encoding="utf-8")
        questions = records.KINDS["questions"].path(self.b_state)
        questions.parent.mkdir(parents=True, exist_ok=True)
        questions.write_text(json.dumps({"questions": [{"id": "q1", "item_id": 55, "item": "Conflux",
                                                        "answered": "no", "seen_at": "2026-08-02T09:00:00+00:00"}]}),
                             encoding="utf-8")
        with self.as_b(), mock.patch.object(records, "_now", clock(5)):
            said = keep_our_own_records(self.settings)
        self.assertTrue(said["taken_at"])
        # Its own recipe is still there, with an id of its own and its own time.
        row = lines_of(path)[0]
        self.assertEqual("Gift of Mine", row["output"])
        self.assertEqual("2026-08-01T09:00:00+00:00", row["changed_at"])
        # Its own project is still there, and his have arrived beside it.
        names = {r["name"] for r in self.b_projects().values()}
        self.assertIn("made on CHINO-DESKTOP", names, "nothing of a viewer's is replaced")
        self.assertIn("Aurora", names, "and the master's records land beside it")
        # And the answer it had already given is still an answer.
        answered = records.records_in(records.read_payload(questions, "questions"), "questions")
        self.assertEqual(["no"], [r["answered"] for r in answered.values()])

    def test_the_copy_beside_is_kept_once_and_the_ids_are_asked_for_every_start(self) -> None:
        """Block 5, section 2: what made CHINO-DESKTOP's three recipes invisible was
        one note standing in front of every file."""
        from compass.viewer import keep_our_own_records

        with self.as_b(), mock.patch.object(records, "_now", clock(5)):
            first = keep_our_own_records(self.settings)
            self.assertTrue(first["first_start"])
            self.assertIn("merged", first)
            again = keep_our_own_records(self.settings)
            self.assertTrue(again, "it still looks at every file")
            self.assertFalse(again["first_start"], "but the copy beside was kept once")
            self.assertNotIn("merged", again)


class TheCaseThatDidNotTravel(TwoPCs):
    """CHINO-DESKTOP on the evening of 17 September, exactly as it was.

    Its questions file already carried ids (block 3 gave it them when it took the
    master whole), so the note saying "this PC has been through the id pass" was
    there - and the recipes file block 4 had just given it, with three recipes and
    no ids, was never looked at.  No ids, no journal line, and DEDICATED-PC never
    heard of the three recipes he confirmed at 18:22, 18:24 and 18:26.
    """

    THREE = (("Gift of Janthir Wanderlust", 902, "2026-09-17T22:22:14+00:00"),
             ("Gift of the Mistburned Isles", 903, "2026-09-17T22:24:41+00:00"),
             ("Gift of Darkness", 900, "2026-09-17T22:26:01+00:00"))

    def setUp(self) -> None:
        super().setUp()
        from compass.viewer import TOOK_THE_MASTER, _notes

        # Its recipes file: three recipes, written before any of this, no ids.
        path = records.KINDS["recipes"].path(self.b_state)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"what": "Recipes you told Compass yourself."}) + "\n"
                        + "".join(json.dumps({
                            "kind": "recipe", "output_item_id": item_id, "output": name,
                            "output_count": 1, "where": MYSTIC_FORGE,
                            "source": "seen on your account, you confirmed",
                            "recorded_at": when, "seen_at": when,
                            "inputs": [{"item_id": 101, "name": "Pile of Crystalline Dust",
                                        "quantity": 250}]}) + "\n"
                            for name, item_id, when in self.THREE), encoding="utf-8")
        # ...and its questions file, which already has its ids.
        questions = records.KINDS["questions"].path(self.b_state)
        questions.parent.mkdir(parents=True, exist_ok=True)
        questions.write_text(json.dumps({"questions": [
            {"id": "q1", "item_id": 55, "item": "Conflux", "answered": "no",
             "seen_at": "2026-09-17T22:20:00+00:00", "changed_at": "2026-09-17T22:20:00+00:00",
             "changed_on": "CHINO-DESKTOP"}]}), encoding="utf-8")
        # ...and the note from block 3 that used to stand in front of every file.
        note = _notes(self.settings) / TOOK_THE_MASTER
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(json.dumps({"what": "block 3's note", "taken_at": at(-60).isoformat()}),
                        encoding="utf-8")

    def start_the_window(self, minutes: float = 1):    # noqa: ANN201
        from compass.viewer import keep_our_own_records

        with self.as_b(), mock.patch.object(records, "_now", clock(minutes)):
            return keep_our_own_records(self.settings, log=None)

    def test_the_recipes_are_given_ids_even_though_the_questions_file_has_them(self) -> None:
        said = self.start_the_window()
        self.assertEqual(3, said["given_ids"].get("recipes"), said["given_ids"])
        self.assertNotIn("questions", said["given_ids"], "that file already had its ids")
        rows = lines_of(records.KINDS["recipes"].path(self.b_state))
        self.assertEqual(3, len(rows))
        for row in rows:
            with self.subTest(recipe=row["output"]):
                self.assertTrue(row["id"])
                self.assertEqual("CHINO-DESKTOP", row["changed_on"])
                self.assertEqual(row["seen_at"], row["changed_at"], "its own time, not today's")

    def test_they_are_written_down_for_the_other_pc(self) -> None:
        self.start_the_window()
        lines = [l for l in records.read_journal(records.journal_path(self.settings))
                 if l.get("kind") == "recipes"]
        self.assertEqual(3, len(lines))
        self.assertEqual({"Gift of Janthir Wanderlust", "Gift of the Mistburned Isles",
                          "Gift of Darkness"}, {l["record"]["output"] for l in lines})
        self.assertEqual({"CHINO-DESKTOP"}, {l["changed_on"] for l in lines})

    def test_and_they_reach_the_recording_pc(self) -> None:
        self.start_the_window()
        self.refresh_b(minutes=2)
        self.merge_on_a(minutes=3)
        rows = lines_of(records.KINDS["recipes"].path(self.a_state))
        self.assertEqual({"Gift of Janthir Wanderlust", "Gift of the Mistburned Isles",
                          "Gift of Darkness"}, {r["output"] for r in rows})
        self.assertEqual({"CHINO-DESKTOP"}, {r["changed_on"] for r in rows})

    def test_the_second_start_gives_nothing_and_writes_nothing(self) -> None:
        self.start_the_window()
        before = records.read_journal(records.journal_path(self.settings))
        said = self.start_the_window(minutes=2)
        self.assertEqual({}, said["given_ids"])
        self.assertEqual(len(before), len(records.read_journal(records.journal_path(self.settings))))


class WhatAScreenReads(TwoPCs):
    def test_matched_forges_are_the_only_ones_counted_and_the_newest_is_last(self) -> None:
        with self.as_b(), mock.patch.object(records, "_now", clock(1)):
            book = RecipeBook.load(self.b_state)
            a_recipe(book, now=at(1))
            a_recipe(book, "Gift of Battle", 901, source=MATCHED_THE_RECIPE,
                     seen_at=at(2).isoformat(), now=at(2))
            a_recipe(book, "Gift of Compasses", 904, source=MATCHED_THE_RECIPE,
                     seen_at=at(3).isoformat(), now=at(3))
        found = matched_forges(self.b_state)
        self.assertEqual(["Gift of Battle", "Gift of Compasses"], [r.output for r in found])
        self.assertEqual({"Gift of Battle": at(2).isoformat(),
                          "Gift of Compasses": at(3).isoformat()}, forged_at(self.b_state))
        self.assertEqual(["Gift of Compasses"],
                         [r.output for r in matched_forges(self.b_state, since=at(2).isoformat())])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
