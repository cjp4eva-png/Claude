"""(Step 6, block 5, section 1) The golden questions of the two new datasets,
asked the way the refresh job asks them.

On 17 September at 23:16 the refresh job fetched all seventeen map icons and then
refused the copy: "map-icons: 1 golden question(s) no longer answer as written
down … got 'could not be asked: name 'k''".  The question's own code raised, and a
question that raises is a refused adoption - the dataset never landed on any PC
and both maps went on drawing without icons.

The fault could not be caught by asking the question of an empty machine: with no
icons loaded it answered "the map icons are not loaded on this machine" and never
reached the broken line.  It is caught here by building a **real adopted copy** in
a scratch reference folder and asking every question of it, which is what the
refresh job does the moment a copy is in place.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.contracts.golden import ASKERS, ask_all, load_questions
from compass.sources.map_icons import MapIconsSource, icons_path
from compass.sources.maps_without_tiles import MapsWithoutTilesSource, list_path
from compass.verify import questions_about, verifier

from tests.compass_support import make_settings, temp_root
from tests.test_the_map_icons import Handed as IconService
from tests.test_the_maps_without_tiles import AMapWorld, Service as TileService, A_JPEG
from tests.test_eternitys_garden_on_its_picture import Found as EternitysGarden, a_picture

#: The picture belongs to the map the service draws nothing of.  Since block 7,
#: section 5 that is not Mistlock Sanctuary: the service draws that one, and the
#: question about this dataset now asks that it is NOT on the list.
WIKI_PICTURE = "https://wiki.guildwars2.com/wiki/Special:FilePath/Armistice_Bastion_map.jpg"


class WithTheWorldArt:
    """The made service, and Eternity's Garden as the real service answers for it (block 34, section 6): zoom 8
    nothing, zoom 7 the same bytes on every floor - the world-map art - and the wiki's own picture."""

    def __init__(self, inner: TileService) -> None:
        self.inner = inner

    def get(self, url: str, **kwargs):             # noqa: ANN001, ANN201
        class Answer:
            pass

        answer = Answer()
        if "Eternity" in url:
            answer.status, answer.body = 200, b"\xff\xd8\xff the garden's picture"
            return answer
        parts = url.split("/")
        if url.endswith(".jpg") and len(parts) >= 6 and parts[-4].lstrip("-").isdigit() \
                and int(parts[-5]) == 1 and int(parts[-3]) in (7, 8) and int(parts[-4]) in (1, 3, 2, 0):
            zoom = int(parts[-3])
            answer.status, answer.body = (404, b"") if zoom == 8 else (200, b"world art bytes")
            return answer
        return self.inner.get(url, **kwargs)


class AMachineWithBothDatasets(unittest.TestCase):
    """A reference folder with both datasets really adopted in it."""

    def setUp(self) -> None:
        from unittest import mock

        self.root = temp_root()
        self.settings = make_settings(self.root)
        icons = MapIconsSource(IconService())
        fetched = icons.fetch(self.root / "staging-icons", self.settings)
        target = icons_path(self.settings.reference.directory)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(fetched.path.read_bytes())

        from compass.maps.places import MapPlaces

        world = AMapWorld()
        # Mistlock Sanctuary as the service really answers for it: drawn, so off
        # the list.  Armistice Bastion is the one with no tiles anywhere, and the
        # wiki's picture is its own (block 7, section 5).
        world.maps[1206] = MapPlaces(id=1206, name="Mistlock Sanctuary",
                                     region="Fractals of the Mists", continent=1, floor=-31,
                                     continent_rect=((100, 100), (356, 356)),
                                     map_rect=((0, 0), (100, 100)))
        world.maps[1315] = MapPlaces(id=1315, name="Armistice Bastion", region="The Mists",
                                     continent=2, floor=3,
                                     continent_rect=((40_000, 40_000), (40_256, 40_256)),
                                     map_rect=((0, 0), (100, 100)))
        # ...and Eternity's Garden, the world-art list's one map (block 34, section 6): its floors from the
        # API's map list, its waypoints, and the picture the fit finds their icons on.
        world.maps[1622] = EternitysGarden()
        api_maps = Path(self.settings.reference.directory) / "api-maps" / "maps.jsonl"
        api_maps.parent.mkdir(parents=True, exist_ok=True)
        api_maps.write_text(json.dumps({"id": 1622, "floors": [1, 3, 2, 0]}) + "\n", encoding="utf-8")
        maps = MapsWithoutTilesSource(WithTheWorldArt(TileService(pictures={WIKI_PICTURE: A_JPEG})))
        from compass.sources import map_fit

        with mock.patch("compass.maps.maps_on_disk", return_value=world.maps), \
                mock.patch.object(map_fit, "decode", lambda body, work: a_picture()):
            got = maps.fetch(self.root / "staging-maps", self.settings)
        listed = list_path(self.settings.reference.directory)
        listed.parent.mkdir(parents=True, exist_ok=True)
        listed.write_bytes(got.path.read_bytes())

    def world(self) -> dict:
        return {"reference_dir": str(self.settings.reference.directory),
                "state_dir": str(self.settings.storage.state_directory)}

    # -- the questions themselves --------------------------------------------

    def test_every_question_of_the_two_new_datasets_answers_on_a_real_copy(self) -> None:
        for dataset in ("map-icons", "maps-without-tiles"):
            questions = questions_about(dataset)
            self.assertTrue(questions, f"nothing asks anything about {dataset}")
            for answer in ask_all(self.world(), include_pending=True, questions=questions):
                with self.subTest(dataset=dataset, question=answer.question.id):
                    self.assertNotIn("could not be asked", answer.got,
                                     f"{answer.question.id} raised: {answer.got}")
                    self.assertTrue(answer.ok, f"{answer.question.id}: {answer.got}")

    def test_the_refresh_job_would_have_adopted_both(self) -> None:
        """The verifier is what the job calls the moment a copy is in place: an
        empty list is "every question still answers as written down"."""
        ask = verifier(self.settings, world_builder=lambda settings: self.world())
        for dataset in ("map-icons", "maps-without-tiles"):
            with self.subTest(dataset=dataset):
                self.assertEqual([], ask(dataset))

    def test_neither_question_needs_a_whole_world_built_to_ask_it(self) -> None:
        """They read one file under the reference folder.  Building the graph,
        the items and the plans to ask "is this a PNG" is eight minutes of work
        for nothing - and it is what made one broken line cost an adoption."""
        from compass.verify import _needs_the_world  # noqa: PLC2701 - the test asks what the job asks

        for dataset in ("map-icons", "maps-without-tiles"):
            with self.subTest(dataset=dataset):
                self.assertFalse(_needs_the_world(questions_about(dataset)))

    def test_a_missing_icon_is_answered_not_raised(self) -> None:
        path = icons_path(self.settings.reference.directory)
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        rows = [r for r in rows if r.get("key") != "vista"]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        answers = ask_all(self.world(), include_pending=True,
                          questions=questions_about("map-icons"))
        said = " ".join(a.got for a in answers)
        self.assertNotIn("could not be asked", said)
        self.assertIn("no picture", said)


class NoQuestionEverRaisesTests(unittest.TestCase):
    """Whatever it is asked of, an asker answers."""

    def test_not_one_of_them_raises_on_a_machine_with_nothing_on_it(self) -> None:
        for question_id, asker in ASKERS.items():
            with self.subTest(question=question_id):
                try:
                    answered = asker({})
                except Exception as exc:  # noqa: BLE001 - that is the thing being tested
                    self.fail(f"{question_id} raised {exc.__class__.__name__}: {exc}")
                self.assertIn(len(answered), (2, 3))
                self.assertIsInstance(answered[0], bool)

    def test_and_every_question_written_down_has_one(self) -> None:
        for question in load_questions():
            with self.subTest(question=question.id):
                self.assertIn(question.id, ASKERS)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
