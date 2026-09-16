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
    """It was a dead button; then it explained itself; now it opens a screen."""

    def test_the_button_can_be_clicked(self) -> None:
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        found = re.search(r'<button[^>]*>Market</button>', markup)
        self.assertIsNotNone(found)
        self.assertNotIn("disabled", found.group(0))
        self.assertIn('id="nav-market"', found.group(0))

    def test_it_opens_the_screen_rather_than_a_note_about_it(self) -> None:
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="market"', markup)
        self.assertIn('id="market-intro"', markup)
        self.assertIn('id="market-boxes"', markup)
        self.assertNotIn('id="market-box"', markup, "the placeholder is gone")
        said = JOINS.sub("", (WEB / "market.js").read_text(encoding="utf-8"))
        self.assertNotIn("Not built yet", said)
        self.assertIn("/api/market", said, "it asks the server for its three boxes")

    def test_the_live_map_is_built_too_now(self) -> None:
        """It was the one thing here that really was unbuilt, and said so."""
        from compass.screens import command

        self.assertFalse(hasattr(command, "MAP_BOX"), "the placeholder is gone")
        markup = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('id="cc-map-box"', markup)
        self.assertIn('id="cc-map-picture"', markup, "the space is the map")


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
