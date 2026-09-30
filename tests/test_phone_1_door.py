"""(phone 1, section 4) The door for the Claude app, and the question log.

The door serves every look-up; it is checked against the current revision of
the protocol (2026-07-28: no ping, caching hints on lists) while the handshake
revisions Claude still opens with keep working; behind Tailscale Funnel it names
itself by the public address Funnel passes on; and every look-up leaves one text
line in state/door/questions.jsonl - his question in his own words, what was
looked for, where the answer came from, how long, how many rows, which login -
and never an answer, a key or a token.

The whole claude.ai flow against a real door process on his real data is
tools/phone_truth_door.py, quoted in the report.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from compass.mcp import door as door_module
from compass.mcp.door import QuestionLog, address_of, answered_from, pin_address, setup
from compass.mcp.protocol import (CACHE_SCOPE, LIST_TTL_MS, METHOD_NOT_FOUND, MODERN, MOST_ANSWER_CHARACTERS,
                                  Protocol, Tool, fitted, tool_result)
from compass.mcp.tools import ASK_THE_GAME, Questions

from tests.compass_support import temp_root


def meta() -> dict:
    return {"io.modelcontextprotocol/protocolVersion": MODERN, "io.modelcontextprotocol/clientCapabilities": {}}


def a_tool() -> Tool:
    return Tool("echo", "Echo", "says it back", {"type": "object", "properties": {}},
                lambda a: {"spoken": "It says it back.", "rows": [{"n": i} for i in range(3)]})


class TheCurrentRevision(unittest.TestCase):
    def setUp(self):
        self.protocol = Protocol([a_tool()])

    def test_lists_carry_their_caching_hints(self):
        listed = self.protocol.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list",
                                       "params": {"_meta": meta()}})["result"]
        self.assertEqual((listed["ttlMs"], listed["cacheScope"]), (LIST_TTL_MS, CACHE_SCOPE))
        found = self.protocol.handle({"jsonrpc": "2.0", "id": 2, "method": "server/discover",
                                      "params": {"_meta": meta()}})["result"]
        self.assertEqual((found["ttlMs"], found["cacheScope"]), (LIST_TTL_MS, CACHE_SCOPE))

    def test_the_current_revision_has_no_ping_and_the_handshake_ones_do(self):
        modern = self.protocol.handle({"jsonrpc": "2.0", "id": 3, "method": "ping", "params": {"_meta": meta()}})
        self.assertEqual(modern["error"]["code"], METHOD_NOT_FOUND)
        legacy = self.protocol.handle({"jsonrpc": "2.0", "id": 4, "method": "ping"})
        self.assertEqual(legacy["result"], {})

    def test_a_handshake_list_has_no_hints_it_does_not_know(self):
        listed = self.protocol.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/list"})["result"]
        self.assertNotIn("ttlMs", listed)


class TheAnswersFit(unittest.TestCase):
    def test_an_answer_too_big_for_the_client_leaves_rows_off_and_says_how_many(self):
        big = {"spoken": "Many rows.", "rows": [{"n": i, "text": "x" * 200} for i in range(2000)]}
        said = fitted(big)
        self.assertLessEqual(len(json.dumps(said)), MOST_ANSWER_CHARACTERS)
        self.assertEqual(said["rows_left_out"], 2000 - len(said["rows"]))
        result = tool_result(big)
        self.assertEqual(result["content"][0]["text"], "Many rows.")
        self.assertLessEqual(len(result["content"][1]["text"]), MOST_ANSWER_CHARACTERS)

    def test_a_small_answer_is_untouched(self):
        small = {"spoken": "Few.", "rows": [{"n": 1}]}
        self.assertEqual(fitted(small), small)


class TheToolsSayWhatTheyAsk(unittest.TestCase):
    def test_the_look_ups_that_ask_the_game_say_so(self):
        tools = {t.name: t.definition()["annotations"] for t in Questions(world=None).tools()}
        for name, hints in tools.items():
            with self.subTest(tool=name):
                self.assertTrue(hints["readOnlyHint"])
                self.assertFalse(hints["destructiveHint"])
                self.assertEqual(hints["openWorldHint"], name in ASK_THE_GAME)


class BehindTailscaleFunnel(unittest.TestCase):
    """Funnel keeps the public name as the Host, sets X-Forwarded-Host and X-Forwarded-Proto: https,
    and marks the request Tailscale-Funnel-Request: ?1 (tailscale ipn/ipnlocal/serve.go)."""

    FUNNEL = {"Host": "dedicated-pc.tail1234.ts.net", "X-Forwarded-Host": "dedicated-pc.tail1234.ts.net",
              "X-Forwarded-Proto": "https", "X-Forwarded-For": "160.79.104.10", "Tailscale-Funnel-Request": "?1"}

    def door(self, address: str = ""):
        return door_module.Door(protocol=Protocol([a_tool()]), login=None, log=None, port=8871, address=address)

    def test_the_metadata_names_the_public_address(self):
        door = self.door()
        base = door.base_for(self.FUNNEL)
        self.assertEqual(base, "https://dedicated-pc.tail1234.ts.net")
        self.assertEqual(door.resource_metadata(base)["resource"], "https://dedicated-pc.tail1234.ts.net/mcp")
        server = door.server_metadata(base)
        self.assertEqual(server["issuer"], "https://dedicated-pc.tail1234.ts.net")
        self.assertTrue(all(server[k].startswith("https://dedicated-pc.tail1234.ts.net/")
                            for k in ("authorization_endpoint", "token_endpoint", "registration_endpoint")))

    def test_on_this_computer_it_is_the_local_address(self):
        self.assertEqual(self.door().base_for({"Host": "127.0.0.1:8871"}), "http://127.0.0.1:8871")

    def test_a_pinned_address_wins_over_whatever_a_request_says(self):
        door = self.door(address="https://dedicated-pc.tail1234.ts.net")
        self.assertEqual(door.base_for({**self.FUNNEL, "Host": "evil.example", "X-Forwarded-Host": "evil.example"}),
                         "https://dedicated-pc.tail1234.ts.net")
        self.assertEqual(door.base_for({"Host": "127.0.0.1:8871"}), "http://127.0.0.1:8871")

    def test_pinning_takes_only_an_https_address(self):
        state = temp_root() / "state"
        self.assertIn("never been set up", pin_address(state, "https://x.ts.net"))
        setup(state)
        self.assertIn("https://", pin_address(state, "http://x.ts.net"))
        self.assertEqual(pin_address(state, "https://Dedicated-PC.tail1234.ts.net/mcp"), "")
        self.assertEqual(address_of(state), "https://dedicated-pc.tail1234.ts.net")


class TheQuestionLog(unittest.TestCase):
    def test_one_text_line_per_look_up_with_his_question_and_no_answer(self):
        folder = temp_root() / "door"
        log = QuestionLog(folder, secrets_of=lambda: ("SECRET-KEY-HALF-000000000000000000",))
        answer = {"spoken": "You have 7,859 gold, 32 silver and 89 copper.",
                  "rows": [{"currency": "Coin", "amount": 78593289}],
                  "read": {"from": [{"from": "record", "age_minutes": 9.6}]}}
        log.add("account", {"client_name": "Claude", "client_id": "compass-abc"},
                arguments={"area": "wallet", "question": "how much gold do i have? SECRET-KEY-HALF-000000000000000000"},
                answer=answer, seconds=0.25)
        text = (folder / "questions.jsonl").read_text(encoding="utf-8")
        self.assertEqual(len(text.splitlines()), 1)
        line = json.loads(text)
        self.assertEqual(line["tool"], "account")
        self.assertEqual(line["looked_for"], {"area": "wallet"})
        self.assertTrue(line["question"].startswith("how much gold do i have?"))
        self.assertEqual(line["from"], "Compass's record, 9 minutes old", "9.6 minutes, rounded down (block 36, 4)")
        self.assertEqual((line["rows"], line["seconds"], line["client"], line["client_id"]),
                         (1, 0.25, "Claude", "compass-abc"))
        self.assertIn("local", line)
        for never in ("7,859 gold", "78593289", "SECRET-KEY-HALF"):
            self.assertNotIn(never, text)

    def test_where_the_answer_came_from_in_words(self):
        self.assertEqual(answered_from({"read": {"from": [{"from": "servers"}]}}), "the game's servers")
        self.assertEqual(answered_from({"read": {"holdings": "10 min ago"}}), "Compass (holdings 10 min ago)")
        self.assertEqual(answered_from({"read": {"prices": "prices from 14:49, 5 min ago"}}),
                         "Compass (prices from 14:49, 5 min ago)")
        self.assertEqual(answered_from(None), "no answer")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
