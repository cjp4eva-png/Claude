"""The Appointments box's words for his own rows (block 56, section 4; his 412 and 415; the block-55 check's Finding 14).

"Pinned by you: none yet." stood above his three listed Hero's Choice Chests (it counted pins only), and each of those
rows carried "unpin" - which REMOVES the row from his list, the act Your list calls "remove".  Now the sentence shows
only when the box holds nothing of his - no pin and no row he listed - and a row he listed says "remove" (its title
"take it off your list"); a pin keeps "unpin".
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from compass.screens import command

SCRIPT = (Path(command.__file__).resolve().parent.parent / "web" / "command.js").read_text(encoding="utf-8")


def box_drawing() -> str:
    return SCRIPT[SCRIPT.index("function renderAppointments("):SCRIPT.index("function renderParking(")]


class HisOwnRowsTests(unittest.TestCase):
    def test_none_yet_only_when_nothing_of_his_is_in_the_box(self) -> None:
        said = box_drawing()
        self.assertIn('if (!a.pinned.length && !(a.yours || []).length) mount.appendChild(el("div", "empty", '
                      'a.none_pinned));', said)
        self.assertEqual(1, said.count("a.none_pinned"))
        self.assertEqual("Pinned by you: none yet.", command.NO_PINS)

    def test_a_row_he_listed_says_remove_and_a_pin_says_unpin(self) -> None:
        said = box_drawing()
        self.assertIn('var UNPIN = { text: "unpin", title: "take it off the Command Center" };', said)
        self.assertIn('var REMOVE = { text: "remove", title: "take it off your list" };', said)
        yours = said[said.index("(a.yours || []).forEach"):]
        yours = yours[:yours.index("});")]
        self.assertRegex(yours, r'takeOff\(line, "/api/command/remove", row\.id\); \},\s*REMOVE\)')
        pins = said[said.index("a.pinned.forEach"):said.index("(a.yours || []).forEach")]
        self.assertRegex(pins, r'takeOff\(line, "/api/command/unpin", row\.id\); \},\s*UNPIN\)')
        self.assertIn('clicky("linkish", UNPIN.text, takeOff(line, "/api/command/unpin", row.id), UNPIN.title)', pins)
        self.assertNotIn("REMOVE", pins)
        self.assertIn('clicky("linkish", link.text, takeIt(line), link.title)', said)
        # Your list's own "remove" is the same words.
        self.assertIn('clicky("linkish", "remove", takeOff(line, "/api/command/remove", row.id),', SCRIPT)
        self.assertIn('"take it off your list"', SCRIPT[SCRIPT.index("function renderChecklist("):])

    def test_the_server_still_takes_a_listed_row_off_by_remove(self) -> None:
        self.assertEqual(0, len(re.findall(r'"/api/command/unpin", row\.id\); \},\s*REMOVE', SCRIPT)))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
