"""The order book's quantity box says what its number is (block 42, section 1(f); the block-41 check's Finding 11 =
question 233).

The facts of 2 October: the box said "pre-filled with what you hold" and was filled with what he can sell after his
plans' needs - Mystic Clover 90 where he holds 99, Glob of Ectoplasm 6,599 where he holds 7,204 (7,204 in a window
whose plans were not worked out yet).  Now the words come from the same place that fills the box
(compass.server.quantity_prefill): "pre-filled with what you can sell: 90 of your 99 (your plans need 9)" when the
plans need some; "pre-filled with what you hold: 7,204" when they need none; "pre-filled with what you hold: 7,204
(your plans are not read yet)" while the plans are being worked out."""

from __future__ import annotations

import unittest
from pathlib import Path

from compass.server import quantity_prefill

WEB = Path(__file__).resolve().parents[1] / "compass" / "web"


def committed(*, reserved: int = 0, held_back: int = 0, safe: int | None) -> dict:
    return {"reserved": reserved, "held_back": held_back, "safe_to_sell": safe}


class TheWordsSayWhatTheNumberIs(unittest.TestCase):
    def test_the_plans_need_some(self) -> None:
        self.assertEqual((90, "pre-filled with what you can sell: 90 of your 99 (your plans need 9)"),
                         quantity_prefill(99, committed(reserved=9, safe=90)))
        self.assertEqual((6599, "pre-filled with what you can sell: 6,599 of your 7,204 (your plans need 605)"),
                         quantity_prefill(7204, committed(reserved=605, safe=6599)))

    def test_the_plans_need_none(self) -> None:
        self.assertEqual((7204, "pre-filled with what you hold: 7,204"), quantity_prefill(7204, committed(safe=7204)))

    def test_while_the_plans_are_being_worked_out(self) -> None:
        self.assertEqual((7204, "pre-filled with what you hold: 7,204 (your plans are not read yet)"),
                         quantity_prefill(7204, committed(safe=None)))

    def test_what_he_holds_back_is_said_too(self) -> None:
        self.assertEqual((85, "pre-filled with what you can sell: 85 of your 99 (your plans need 9; you hold back 5)"),
                         quantity_prefill(99, committed(reserved=9, held_back=5, safe=85)))
        self.assertEqual((94, "pre-filled with what you can sell: 94 of your 99 (you hold back 5)"),
                         quantity_prefill(99, committed(held_back=5, safe=94)))
        self.assertEqual((94, "pre-filled with what you can sell: 94 of your 99 (you hold back 5; your plans are not "
                              "read yet)"), quantity_prefill(99, committed(held_back=5, safe=None)))

    def test_none_held_or_nothing_recorded(self) -> None:
        self.assertEqual((0, "pre-filled with what you hold: none"), quantity_prefill(0, committed(safe=0)))
        self.assertEqual((0, "pre-filled with nothing: your holdings are not recorded yet"),
                         quantity_prefill(None, committed(safe=None)))

    def test_an_item_the_game_does_not_let_him_list_says_so(self) -> None:
        """Block 43, section 1(g) (his 247): Mystic Clover said "what you can sell: 90 of your 99" under "it cannot be
        listed on the trading post".  The box's number stays; its words say it cannot be listed."""
        self.assertEqual((90, "cannot be listed on the trading post"),
                         quantity_prefill(99, committed(reserved=9, safe=90), listable=False))
        self.assertEqual((7204, "cannot be listed on the trading post"),
                         quantity_prefill(7204, committed(safe=7204), listable=False))
        self.assertEqual((90, "pre-filled with what you can sell: 90 of your 99 (your plans need 9)"),
                         quantity_prefill(99, committed(reserved=9, safe=90), listable=True))

    def test_the_page_takes_the_words_from_the_answer(self) -> None:
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('<input id="qty" type="number" min="0" step="1"><span id="qty-words"></span>', html)
        self.assertNotIn("pre-filled with what you hold</span>", html)
        self.assertIn('$("qty-words").textContent = d.quantity_words || "";',
                      (WEB / "app.js").read_text(encoding="utf-8"))

    def test_the_item_answer_fills_the_box_and_says_it_from_one_place(self) -> None:
        import inspect

        from compass import server

        body = inspect.getsource(server.item_payload)
        self.assertIn("prefilled, prefill_words = quantity_prefill(held, position_tab[\"committed\"], listable=ok)", body)
        self.assertIn("ok, reason = graph.tradable(item)", body, "the tradable flag the page shows is the box's too")
        self.assertIn('"walk": walk(book, quantity if quantity is not None else prefilled),', body)
        self.assertIn('"quantity_words": prefill_words,', body)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
