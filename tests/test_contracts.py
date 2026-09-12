"""The contract is the specification; the loader is tested against it.

Never the other way round.  Four properties vanished from the wiki pull in a
rewrite and nobody noticed until a count guard fired on a different one; a fifth
was still missing after that.  A list of names in the code cannot catch its own
omissions, so these tests read the contract file and hold the code to it.
"""

from __future__ import annotations

import json
import unittest

from compass.contracts import Contract, check, load_contracts
from compass.contracts.contract import CONTRACTS_DIR


class ContractsAreReadableTests(unittest.TestCase):
    def test_every_contract_file_parses(self) -> None:
        contracts = load_contracts()
        self.assertTrue(contracts, "there is at least one contract")
        for name, contract in contracts.items():
            self.assertEqual(name, contract.dataset)
            self.assertTrue(contract.what, f"{name} says what it is for")
            self.assertTrue(contract.requires, f"{name} requires something")

    def test_every_requirement_has_a_floor_from_a_real_load(self) -> None:
        for name, contract in load_contracts().items():
            for requirement in contract.requires:
                self.assertGreaterEqual(requirement.minimum, 1,
                                        f"{name}/{requirement.name} has no floor")

    def test_every_source_is_guarded_by_a_contract(self) -> None:
        # Decided by the owner on 2026-09-12, when the refresh became automatic:
        # a source nobody checks is a source that can replace good data with
        # rubbish while everyone is asleep.  A dataset is guarded either by a
        # contract of its own or by being named in a group contract.
        from compass.sources import source_names
        from compass.sources.arenanet import ENDPOINTS

        contracts = load_contracts()
        named_in_a_group = {name for c in contracts.values() for name in c.names}
        unguarded = [name for name in tuple(source_names()) + tuple(e.name for e in ENDPOINTS)
                     if name not in contracts and name not in named_in_a_group]
        self.assertEqual([], unguarded,
                         "every source needs a contract before it may refresh itself: "
                         "write one in compass/contracts/ with floors measured from the "
                         "data on disk")

    def test_every_arenanet_dataset_is_in_the_group_contract(self) -> None:
        from compass.sources.arenanet import ENDPOINTS

        group = load_contracts()["api-datasets"]
        self.assertEqual(sorted(e.name for e in ENDPOINTS), sorted(group.names),
                         "the group contract names every ArenaNet dataset and nothing else")

    def test_a_contract_file_is_named_after_its_dataset(self) -> None:
        for path in CONTRACTS_DIR.glob("*.json"):
            if path.stem == "golden-questions":
                continue                      # questions, not a contract
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(path.stem, raw["dataset"])


class TheWikiPullMatchesItsContractTests(unittest.TestCase):
    """The one that would have caught the four vanished properties."""

    def setUp(self) -> None:
        from compass.sources.wiki_requirements import ALL_QUERIES
        self.contract = load_contracts()["wiki-requirements"]
        self.asked = [q.name for q in ALL_QUERIES]

    def test_the_code_asks_for_exactly_what_the_contract_requires(self) -> None:
        required = set(self.contract.names)
        asked = set(self.asked)
        self.assertEqual(set(), required - asked,
                         f"the contract requires properties the pull does not ask for: {sorted(required - asked)}")
        self.assertEqual(set(), asked - required,
                         f"the pull asks for properties the contract does not name: {sorted(asked - required)}")

    def test_no_property_is_asked_for_twice(self) -> None:
        self.assertEqual(len(self.asked), len(set(self.asked)))

    def test_the_contract_says_which_side_each_fact_is_keyed_on(self) -> None:
        from compass.sources.wiki_requirements import ALL_QUERIES
        by_name = {q.name: q for q in ALL_QUERIES}
        for requirement in self.contract.requires:
            query = by_name[requirement.name]
            expected = "item" if (query.key_printout or query.records_field) else "subject"
            self.assertEqual(expected, requirement.keyed_on,
                             f"{requirement.name} is keyed on {expected} but the contract says "
                             f"{requirement.keyed_on or '(nothing)'}")

    def test_the_five_that_went_missing_are_all_named(self) -> None:
        for name in ("Has story step number", "Has achievement objectives", "Has recipe source",
                     "Salvages into", "Contains item in reward track"):
            self.assertIsNotNone(self.contract.requirement(name), f"{name} is not in the contract")

    def test_a_property_truncated_before_has_a_floor_above_the_cap(self) -> None:
        # 5,500 is what the wiki's offset reset produced. A floor at or below it
        # would let the same truncation through again.
        for name in ("Learned from recipe sheet", "Has recipe source"):
            self.assertGreater(self.contract.requirement(name).minimum, 5_500,
                               f"{name} could be truncated to 5,500 again without failing")


class CheckingTests(unittest.TestCase):
    def contract(self) -> Contract:
        return Contract.from_dict({
            "dataset": "x", "what": "a test", "unit": "property", "minimum_total": 10,
            "requires": [{"name": "a", "minimum": 5}, {"name": "b", "minimum": 2}],
        })

    def test_everything_present_and_full_passes(self) -> None:
        result = check(self.contract(), {"a": 7, "b": 3})      # ten between them, the whole-set floor
        self.assertTrue(result.ok)
        self.assertIn("contract satisfied", result.describe())

    def test_a_missing_name_is_named(self) -> None:
        result = check(self.contract(), {"a": 5})
        self.assertFalse(result.ok)
        self.assertEqual(["b"], result.missing)
        self.assertIn("b", result.describe())

    def test_a_short_count_says_how_short(self) -> None:
        result = check(self.contract(), {"a": 1, "b": 2})
        self.assertFalse(result.ok)
        self.assertIn("a 1 of 5", result.short[0])

    def test_the_whole_dataset_has_a_floor_too(self) -> None:
        result = check(self.contract(), {"a": 5, "b": 2}, total=3)
        self.assertFalse(result.ok)
        self.assertIn("the whole dataset", result.short[-1])

    def test_a_first_load_is_checked_the_same_as_a_later_one(self) -> None:
        # Nothing here looks at a previous copy, so a fresh machine is protected.
        import inspect
        from compass.contracts import contract as module
        source = inspect.getsource(module.check)
        for word in ("previous", "existing", "before"):
            self.assertNotIn(f"{word}_copy", source)


class TheGuardIsOnByDefaultTests(unittest.TestCase):
    """The tests switch it off because a test world is deliberately tiny.  That it
    is on otherwise, and does refuse, is checked here."""

    def test_the_setting_defaults_to_on(self) -> None:
        from gw2api.settings import OPTIONS
        option = next(o for o in OPTIONS if o.path == "reference.check_contracts")
        self.assertIs(True, option.default)

    def test_a_real_settings_file_has_it_on(self) -> None:
        from gw2api.settings import ReferenceSettings
        self.assertTrue(ReferenceSettings().check_contracts)

    def test_adoption_refuses_a_dataset_that_fails_its_contract(self) -> None:
        from compass.pipeline import contract_problems
        problems = contract_problems("mysticcrafting", {"Vendor": 5, "Recipe": 4})
        self.assertTrue(problems)
        self.assertTrue(any("floor" in p or "requires" in p for p in problems))

    def test_adoption_names_what_is_missing_rather_than_just_failing(self) -> None:
        from compass.pipeline import contract_problems
        problems = contract_problems("wiki-requirements", {"Has requirement": 12000})
        self.assertIn("Contains item in reward track", " ".join(problems))

    def test_it_owes_nothing_to_a_previous_copy(self) -> None:
        # A first load on a fresh machine is refused exactly as a later one is.
        from compass.pipeline import contract_problems
        self.assertTrue(contract_problems("api-items", {"records": 1}))


class EveryLoadedDatasetHasAContractTests(unittest.TestCase):
    def test_the_datasets_the_walk_depends_on_are_all_covered(self) -> None:
        from compass.cli import WALK_SOURCES
        contracts = load_contracts()
        api = set(contracts["api-datasets"].names)
        for name in WALK_SOURCES:
            covered = name in contracts or name in api
            self.assertTrue(covered, f"{name} is walked but has no contract")


if __name__ == "__main__":
    unittest.main()
