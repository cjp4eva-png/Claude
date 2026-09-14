"""Three small wrong words, and the button that said nothing."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "compass" / "web"
README = Path(__file__).resolve().parent.parent / "README.md"

#: A sentence written as one string split over two lines of source; the joins
#: come out before it is read, so the sentence can be pinned as he reads it.
JOINS = re.compile(r'"\s*\+\s*\n\s*"')


class TheMarketButtonSaysItsSentenceTests(unittest.TestCase):
    """Every other unbuilt thing explains itself; this one was disabled and
    silent."""

    def test_the_button_can_be_clicked(self) -> None:
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        found = re.search(r'<button[^>]*>Market</button>', markup)
        self.assertIsNotNone(found)
        self.assertNotIn("disabled", found.group(0))
        self.assertIn('id="nav-market"', found.group(0))

    def test_it_opens_a_panel_that_says_what_is_coming(self) -> None:
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="market"', markup)
        self.assertIn('id="market-box"', markup)
        # The sentence is one string split over two lines of source, so the
        # joins come out before it is read.
        said = JOINS.sub("", (WEB / "market.js").read_text(encoding="utf-8"))
        self.assertIn("Not built yet. This is the Market: where the opportunities are; "
                      "the scanner and the price alerts come here.", said)

    def test_it_reads_like_the_live_maps_treatment(self) -> None:
        from compass.screens.command import MAP_BOX

        said = (WEB / "market.js").read_text(encoding="utf-8")
        self.assertTrue(MAP_BOX.startswith("Not built yet."))
        self.assertIn("Not built yet.", said)


class EveryCommandIsInTheReadmeTests(unittest.TestCase):
    def test_all_of_them(self) -> None:
        from compass.cli import build_parser

        commands: list[str] = []
        for action in build_parser()._actions:
            if hasattr(action, "_name_parser_map"):
                commands = sorted(action._name_parser_map)
        readme = README.read_text(encoding="utf-8")
        missing = [c for c in commands if f"compass {c}" not in readme]
        self.assertEqual([], missing, f"undocumented: {missing}")
        self.assertTrue(commands)

    def test_the_refresh_job_line_agrees_with_its_own_help(self) -> None:
        from compass.cli import build_parser

        readme = README.read_text(encoding="utf-8")
        for action in build_parser()._actions:
            if hasattr(action, "_name_parser_map"):
                job = action._name_parser_map["refresh-job"]
                for inner in job._actions:
                    if hasattr(inner, "_name_parser_map"):
                        for name in inner._name_parser_map:
                            self.assertIn(f"compass refresh-job {name}", readme, name)


class TokensCssHoldsEveryColourTests(unittest.TestCase):
    """A colour literal outside tokens.css is a colour the design session cannot
    change by editing one list."""

    def test_no_literal_anywhere_else(self) -> None:
        colour = re.compile(r"rgba?\(|#[0-9a-fA-F]{3,8}")
        found: list[str] = []
        for path in sorted(WEB.iterdir()):
            if path.name == "tokens.css" or not path.is_file():
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if colour.search(line):
                    found.append(f"{path.name}:{number}")
        self.assertEqual([], found, f"colour literals outside tokens.css: {found}")

    def test_the_shadows_and_the_backdrop_are_named(self) -> None:
        said = (WEB / "tokens.css").read_text(encoding="utf-8")
        for token in ("--shadow:", "--shadow-deep:", "--backdrop:"):
            self.assertIn(token, said, token)

    def test_it_no_longer_calls_its_own_values_placeholders(self) -> None:
        said = (WEB / "tokens.css").read_text(encoding="utf-8")
        self.assertNotIn("are placeholders", said)
        self.assertIn("until the design session hands over a new one", said)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
