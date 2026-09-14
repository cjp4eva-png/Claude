"""Every contract has a question, and every question needs something real.

Six of the twenty contracts were named by no question at all, so a dataset could
keep its row count while what the rows meant changed underneath it - which is
the exact failure the golden questions exist to catch.  And five `needs` entries
named nothing that exists, so a typo there required nothing of anybody.
"""

from __future__ import annotations

import unittest

from compass.contracts import load_contracts, load_questions


def api_datasets_covers() -> set[str]:
    """The datasets the group contract counts, each of which is a real pull."""
    contract = load_contracts().get("api-datasets")
    return set(contract.names) if contract is not None else set()


class EveryContractIsAskedSomethingTests(unittest.TestCase):
    def test_all_twenty(self) -> None:
        contracts = set(load_contracts())
        asked = {need for q in load_questions() for need in (q.needs or ())}
        unasked = sorted(contracts - asked)
        self.assertEqual([], unasked, f"no question names: {unasked}")

    def test_and_there_are_twenty_of_them(self) -> None:
        self.assertGreaterEqual(len(load_contracts()), 20)


class EveryNeedsEntryNamesSomethingRealTests(unittest.TestCase):
    """api-items, api-achievements, api-masteries, api-wizardsvault and
    api-wizardsvault-listings are not contract files: they are requirements
    inside the api-datasets contract.  Naming them is fine; naming nothing at
    all is not, and there was no rule saying so."""

    def test_every_one_of_them(self) -> None:
        known = set(load_contracts()) | api_datasets_covers()
        bad: list[str] = []
        for question in load_questions():
            for need in question.needs or ():
                if need not in known:
                    bad.append(f"{question.id} needs {need!r}")
        self.assertEqual([], bad, "; ".join(bad))

    def test_the_group_contract_really_does_cover_those_five(self) -> None:
        covered = api_datasets_covers()
        for name in ("api-items", "api-achievements", "api-masteries", "api-wizardsvault",
                     "api-wizardsvault-listings"):
            self.assertIn(name, covered, name)

    def test_a_question_about_the_account_may_need_no_dataset(self) -> None:
        """"Are all his characters readable" asks the account read, not a pull.
        The rule is that a need names something real, not that there is one."""
        without = [q.id for q in load_questions() if not q.needs]
        for one in without:
            self.assertTrue(one, "a question with no needs still has an id")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
