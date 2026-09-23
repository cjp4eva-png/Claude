"""The map window keeps its cards, so the trail's Delete works (block 15, section
4b; list item 95).

His words of 21 September: "i just tried to delete the trails i made in
mistlock sanctuary map in compass and they dont delete, i keep pressing delete
and it does nothing".  The row's Delete asks once in place and the second press
deletes - but the window read its whole payload once a second and built every
card again, so the second press landed on a new button.  The cards are built
again only when what they show changed; Erase says what it does.
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "compass" / "web"


class TheMapWindowKeepsItsCardsTests(unittest.TestCase):
    def test_the_cards_are_built_again_only_when_the_stamp_moved(self) -> None:
        source = (WEB / "mapwindow.js").read_text(encoding="utf-8")
        self.assertIn('if (cards.dataset.stamp !== stamp || !cards.childNodes.length) {', source)
        self.assertIn("cards.dataset.built = ", source)
        self.assertIn("[position, timed, wvw].forEach(function (make) {", source, "the live things, in place")
        self.assertNotIn('setInterval(function () { draw(chosen); }, 1000);\n  cards.textContent', source)

    def test_erase_in_its_three_states(self) -> None:
        source = (WEB / "trails.js").read_text(encoding="utf-8")
        self.assertIn("if (making && !picked) {", source, "a drawing under way is cleared")
        self.assertIn('say("trail-erase", (words.delete_asks || "").replace("{name}", picked.name || ""));', source,
                      "a picked trail: the same two-press ask, in place")
        self.assertIn('post("/api/trails/delete", { id: id })', source)
        self.assertIn('say("trail-hint", words.erase_nothing || "");', source)

    def test_the_words_come_down_in_the_payload(self) -> None:
        from compass.screens import map as screen

        card = screen.trails_card([])
        self.assertEqual("nothing to erase: pick a trail and press Delete, or start drawing", card["words"]["erase_nothing"])
        self.assertEqual("delete {name}? it cannot be undone", card["words"]["delete_asks"])



if __name__ == "__main__":  # pragma: no cover
    unittest.main()
