"""Block 40, section 1(c) (the check of f77132c, Finding 4; his 151): a window given --config never looks for a
settings file of its own.

The Item tab's "Get more" for an item nothing prices asked ``projects.plan._reference_folder`` where the reference data
lives; a window's graph did not say, so it loaded settings from the default place - with no GW2_CONFIG, his
config.local.json.  Now the window hands its own reference folder in, and every graph the program builds carries the
folder its settings named, so the fallback is never reached in a window.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from compass import server
from compass.projects import plan


class Seen:
    """Everywhere, as far as the test is concerned: what folder it was asked to read."""

    folders: list = []

    def __init__(self, reference_dir, **kwargs) -> None:  # noqa: ANN001, ANN003
        Seen.folders.append(str(reference_dir))

    def ways(self, **kwargs):  # noqa: ANN003, ANN201
        return [SimpleNamespace(words="dropped by a made thing")]


def no_settings_file(*args, **kwargs):  # noqa: ANN002, ANN003, ANN201
    raise AssertionError("a settings file was looked for")


class TheWaysAnyoneKnowsTests(unittest.TestCase):
    def setUp(self) -> None:
        Seen.folders = []
        patches = [mock.patch("compass.everywhere.Everywhere", Seen),
                   mock.patch("gw2api.settings.load_settings", no_settings_file)]
        for one in patches:
            one.start()
            self.addCleanup(one.stop)
        self.item = SimpleNamespace(id=86374, name="Karmic Retribution")

    def test_the_folder_handed_in_is_the_one_read(self) -> None:
        graph = SimpleNamespace(reference=SimpleNamespace(), curated=None, yours=None, account=None)
        said = server._ways_anyone_knows(graph, self.item, "S:/scratch/reference")
        self.assertEqual(["S:/scratch/reference"], Seen.folders)
        self.assertEqual(["dropped by a made thing"], said)

    def test_a_graph_that_knows_its_folder_needs_none_handed_in(self) -> None:
        graph = SimpleNamespace(reference_dir="S:/its/reference", reference=SimpleNamespace(), curated=None,
                                yours=None, account=None)
        server._ways_anyone_knows(graph, self.item)
        self.assertEqual(["S:/its/reference"], Seen.folders)

    def test_the_folder_handed_in_wins_over_the_graphs(self) -> None:
        graph = SimpleNamespace(reference_dir="S:/its/reference", reference=SimpleNamespace(), curated=None,
                                yours=None, account=None)
        server._ways_anyone_knows(graph, self.item, "S:/the/windows")
        self.assertEqual(["S:/the/windows"], Seen.folders)


class AGraphCarriesItsFolderTests(unittest.TestCase):
    def test_the_plan_asks_the_graph_never_a_settings_file(self) -> None:
        with mock.patch("gw2api.settings.load_settings", no_settings_file):
            self.assertEqual("S:/its/reference", plan._reference_folder(SimpleNamespace(reference_dir="S:/its/reference")))

    def test_a_graph_read_again_keeps_its_folder(self) -> None:
        from compass.graph.valuation import Graph

        graph = Graph(SimpleNamespace(items={}, recipes={}, currencies={}), SimpleNamespace(), None)
        graph.reference_dir = "S:/its/reference"
        again = graph.again_with(market=SimpleNamespace())
        self.assertEqual("S:/its/reference", again.reference_dir)

    def test_the_factory_stamps_every_graph_it_builds(self) -> None:
        import inspect

        from compass.graph import factory

        said = inspect.getsource(factory.build_graph)
        self.assertIn("graph.reference_dir = str(settings.reference.directory)", said)

    def test_get_more_hands_the_windows_folder_in(self) -> None:
        import inspect

        said = inspect.getsource(server.AppState._run_getmore)
        self.assertEqual(2, said.count("reference_dir=self.settings.reference.directory"))


if __name__ == "__main__":
    unittest.main()
