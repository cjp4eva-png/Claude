"""Every tab fills the window (block 34, section 3; item 181, his word of 29 Sep: "every tab fills the window").

One rule carries every tab's page: `.page` in app.css.  It capped the page at 1,400 px and centred it, so on
a 2,000-px window about 300 px stood empty at each side.  The cap goes; the page keeps its 20 px of padding
at each side and nothing else in the rule changes.  The panels, dialogs, forms and boxes that carry a width
of their own keep it.
"""

from __future__ import annotations

import unittest

from tests.test_one_class_one_job import WEB, rules_of


def rule(selector: str) -> str:
    bodies = [body for _, sel, body in rules_of(WEB / "app.css") if sel.strip() == selector]
    if not bodies:
        raise AssertionError(f"no rule for {selector}")
    return ";".join(bodies)


class EveryTabFillsTheWindow(unittest.TestCase):
    def test_the_page_has_no_cap_and_keeps_its_padding(self) -> None:
        body = rule(".page")
        self.assertNotIn("max-width", body)
        self.assertIn("padding:16px 20px 40px", body)
        css = (WEB / "app.css").read_text(encoding="utf-8")
        self.assertNotIn("1400px", css)

    def test_every_tab_lives_in_the_one_page(self) -> None:
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertEqual(1, html.count('<main class="page">'))
        for tab in ("command", "item", "market", "gemstore", "projects", "drops", "returns", "settings"):
            self.assertIn(f'id="nav-{tab}"', html)

    def test_the_parts_with_their_own_width_keep_it(self) -> None:
        self.assertIn("width:460px", rule("dialog"))
        self.assertIn("width:420px", rule(".keybox"))
        self.assertIn("max-width:560px", rule(".pinrow .pickwrap"))
        self.assertIn("max-width:380px", rule(".dcontrols .searchbox"))
        self.assertIn("max-width:210px", rule(".alertrow input[type=file]"))
        self.assertIn("width: 320px", rule("#cc-map-picture"))


if __name__ == "__main__":
    unittest.main()
