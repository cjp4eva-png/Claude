"""`check` and the golden question judge a copy made by older code as the refresh job will (block 49, section 5's
follow-up): on his PC, between the install and the refresh job's next pass, Snow Crows' copy in use was made before it
counted the AccessiBuilds and its pick lists keep block 48's order - neither is a fault of the data.  Made files only.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from compass.cli import OK, INFO, _contract_line, contract_verdict
from compass.contracts.golden import _every_character_has_its_build_or_its_sentence as ask
from compass.rotations import builds_path

from tests.compass_support import make_settings, temp_root

COUNTS = {"characters": 28, "matched": 8, "builds": 142, "benchmark_list": 188, "refused": 12}


class AnOlderCopy(unittest.TestCase):
    def test_a_count_asked_since_the_copy_was_made_is_not_checked(self) -> None:
        line = _contract_line("snowcrows-rotations", dict(COUNTS), "2026-10-04T04:51:09+00:00", older_code=True)
        self.assertEqual("contract not checked: this copy was made by older code, before it counted accessibuilds - "
                         "the refresh job makes it again at its next pass", line)
        self.assertEqual(INFO, contract_verdict("snowcrows-rotations", COUNTS, line)[0])
        line = _contract_line("snowcrows-rotations", dict(COUNTS), "2026-10-04T04:51:09+00:00")
        self.assertEqual("contract NOT satisfied - 1 missing: accessibuilds", line, "a copy of this code: a fault")
        line = _contract_line("snowcrows-rotations", dict(COUNTS, accessibuilds=20), older_code=True)
        self.assertEqual(OK, contract_verdict("snowcrows-rotations", COUNTS, line)[0])

    def test_lists_of_before_keep_their_order_and_an_accessibuild_is_never_untimed(self) -> None:
        root = temp_root()
        settings = make_settings(root)
        reference = Path(settings.reference.directory)
        (reference / "rotations" / "thief").mkdir(parents=True)
        (reference / "rotations" / "thief" / "accessibuilds-made.json").write_text(
            json.dumps({"kind": "priority", "loop": [], "log": None}), encoding="utf-8")
        choices = [{"slug": "b", "specialisation": "Specter"}, {"slug": "a", "specialisation": "Antiquary"}]
        said = {"counts": {"builds": 2, "read": 1, "cannot be read": 1, "not read yet": 0}, "builds": {
            "a": {"slug": "a", "file": None, "cannot_read": "made"},
            "accessibuilds-made": {"slug": "accessibuilds-made", "profession": "thief", "accessibuild": True,
                                   "file": "thief/accessibuilds-made.json"}},
                "characters": [{"character": "Made", "profession": "Thief", "choices": choices, "matched": None,
                                "sentence": "no benchmark build matches Made's bar: made"}]}
        builds_path(reference).write_text(json.dumps(said), encoding="utf-8")
        ok, got, _ = ask({"settings": settings})
        self.assertTrue(ok, got)
        self.assertNotIn("out of the order", got, "a copy of before: its own order")
        self.assertNotIn("not timed", got, "an AccessiBuild has no log to time it")
        said["counts_by_site"] = {"Snow Crows": {"builds": 2, "read": 1}}
        builds_path(reference).write_text(json.dumps(said), encoding="utf-8")
        ok, got, _ = ask({"settings": settings})
        self.assertIn("1 pick list out of the order of the low intensity builds first, then the specialisations", got)


if __name__ == "__main__":
    unittest.main()
