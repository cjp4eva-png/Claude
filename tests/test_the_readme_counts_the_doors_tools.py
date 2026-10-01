"""Block 40, section 1(e): the README's door section counts its tools.

It said "Nine tools" and "the same nine questions" while compass/mcp/tools.py defined 18.  The README now says how many
and names each tool with its own one-line title; this holds the two equal, so the next tool keeps them so.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.mcp.tools import Questions

README = Path(__file__).resolve().parents[1] / "README.md"


def the_tools() -> list:
    return Questions(SimpleNamespace(), servers=None).tools()


class TheReadmeCountsTheToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.readme = README.read_text(encoding="utf-8")
        self.tools = the_tools()

    def test_the_count_of_the_server_and_of_the_door(self) -> None:
        server = re.search(r"(\d+) tools, each answering in plain words", self.readme)
        door = re.search(r"\*\*The door\*\* is the same (\d+) questions over HTTP", self.readme)
        self.assertIsNotNone(server, "the README's sentence for the server's tools")
        self.assertIsNotNone(door, "the README's sentence for the door")
        self.assertEqual(len(self.tools), int(server.group(1)), "the README counts the tools compass/mcp/tools.py makes")
        self.assertEqual(len(self.tools), int(door.group(1)), "the door asks the same questions")

    def test_each_tool_named_with_its_own_title(self) -> None:
        start = self.readme.index("tools, each answering in plain words")
        listed = re.findall(r"^- `([a-z_]+)` - (.+)$", self.readme[start:self.readme.index("Every tool only reads", start)],
                            re.M)
        self.assertEqual([(tool.name, tool.title) for tool in self.tools], listed)


if __name__ == "__main__":
    unittest.main()
