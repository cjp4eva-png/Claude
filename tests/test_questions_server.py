"""(11.1) The question server: the protocol, the pipe, and a world that never writes his store.

``python -m compass mcp`` answers the Model Context Protocol over standard input
and output with the nine tools of prompt 11 and nothing else.  It speaks the
current, stateless revision and the older handshake one, because the Claude app
and the claude.ai connector may open either way.

The world it answers from is the window's resident data pointed at a copy of
his state, topped up from his as it changes, so a question can never move one
of his files.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

from compass.mcp.protocol import (INVALID_PARAMS, LEGACY, METHOD_NOT_FOUND, MODERN, UNSUPPORTED_VERSION,
                                  Protocol, Session, Tool)
from compass.mcp.stdio import Pipe
from compass.mcp.tools import Questions
from compass.mcp.world import OWNER_FILE, PREFIX, StateCopy, World, remove_abandoned, scratch_settings

from tests.compass_support import make_settings, temp_root

NINE = ["whats_next_today", "project_status", "next_steps", "plan_goal", "do_i_hold", "where_am_i",
        "market_now", "health", "about_item"]


def meta(**over) -> dict:
    found = {"io.modelcontextprotocol/protocolVersion": MODERN,
             "io.modelcontextprotocol/clientCapabilities": {},
             "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"}}
    found.update(over)
    return found


def a_tool(name: str = "echo") -> Tool:
    return Tool(name, name, "says what it was asked", {"type": "object"},
                lambda a: {"spoken": f"You asked {a.get('what', 'nothing')}.", "rows": [dict(a)]})


#: Phone 1 (27 September): the broad look-ups beside the nine, so any question about
#: his account can be answered - his words: "IT ALSO CANNOT BE LIMITED TO JUST THOSE
#: FEW QUESTIONS YOU HAVE ON THE LIST".
#: ...and trades_totals beside trades since block 42 (section 4): his trades added up by item.
BROAD = ["account", "find", "item", "trades", "trades_totals", "market", "drops", "unlock", "story", "game_api"]


class TheToolsAreTheNine(unittest.TestCase):
    def test_the_list_is_exactly_the_nine_tools_of_section_two(self):
        questions = Questions(world=None)
        self.assertEqual([tool.name for tool in questions.tools()], NINE + BROAD)

    def test_every_tool_takes_his_question_in_his_own_words(self):
        for tool in Questions(world=None).tools():
            with self.subTest(tool=tool.name):
                said = tool.definition()["inputSchema"]["properties"]["question"]
                self.assertEqual(said["type"], "string")
                self.assertIn("word for word", said["description"])
                self.assertNotIn("question", tool.definition()["inputSchema"].get("required") or [])

    def test_every_tool_says_it_only_reads(self):
        for tool in Questions(world=None).tools():
            with self.subTest(tool=tool.name):
                hints = tool.definition()["annotations"]
                self.assertTrue(hints["readOnlyHint"])
                self.assertFalse(hints["destructiveHint"])
                self.assertEqual(tool.definition()["inputSchema"]["type"], "object")

    def test_the_protocol_lists_the_nine_and_offers_nothing_else(self):
        protocol = Protocol(Questions(world=None).tools())
        listed = protocol.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta()}})
        self.assertEqual([t["name"] for t in listed["result"]["tools"]], NINE + BROAD)
        discovered = protocol.handle({"jsonrpc": "2.0", "id": 2, "method": "server/discover",
                                      "params": {"_meta": meta()}})
        self.assertEqual(discovered["result"]["capabilities"], {"tools": {"listChanged": False}})
        for method in ("resources/list", "prompts/list", "resources/read", "sampling/createMessage"):
            with self.subTest(method=method):
                refused = protocol.handle({"jsonrpc": "2.0", "id": 3, "method": method, "params": {"_meta": meta()}})
                self.assertEqual(refused["error"]["code"], METHOD_NOT_FOUND)


class TheCurrentRevision(unittest.TestCase):
    def setUp(self):
        self.protocol = Protocol([a_tool()])

    def test_discover_names_the_revision_and_the_server(self):
        found = self.protocol.handle({"jsonrpc": "2.0", "id": "d", "method": "server/discover",
                                      "params": {"_meta": meta()}})["result"]
        self.assertEqual(found["resultType"], "complete")
        self.assertEqual(found["supportedVersions"], [MODERN])
        self.assertEqual(found["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "compass")

    def test_a_call_carries_the_spoken_words_first_and_the_structure_beside_them(self):
        found = self.protocol.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                      "params": {"name": "echo", "arguments": {"what": "gold"}, "_meta": meta()}})
        result = found["result"]
        self.assertEqual(found["id"], 7)
        self.assertEqual(result["resultType"], "complete")
        self.assertFalse(result["isError"])
        self.assertEqual(result["content"][0], {"type": "text", "text": "You asked gold."})
        self.assertEqual(json.loads(result["content"][1]["text"]), result["structuredContent"])
        self.assertEqual(result["structuredContent"]["rows"], [{"what": "gold"}])

    def test_an_unknown_version_is_refused_with_the_versions_it_speaks(self):
        found = self.protocol.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list",
                                      "params": {"_meta": meta(**{"io.modelcontextprotocol/protocolVersion": "1900-01-01"})}})
        self.assertEqual(found["error"]["code"], UNSUPPORTED_VERSION)
        self.assertEqual(found["error"]["data"], {"supported": [MODERN], "requested": "1900-01-01"})

    def test_a_request_without_its_capabilities_is_malformed(self):
        partial = meta()
        del partial["io.modelcontextprotocol/clientCapabilities"]
        found = self.protocol.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": partial}})
        self.assertEqual(found["error"]["code"], INVALID_PARAMS)

    def test_an_unknown_tool_is_a_protocol_error_and_a_bad_argument_a_tool_error(self):
        unknown = self.protocol.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": "delete_everything", "_meta": meta()}})
        self.assertEqual(unknown["error"]["code"], INVALID_PARAMS)

        def picky(arguments):
            raise ValueError("count must be a whole number")

        protocol = Protocol([Tool("picky", "picky", "", {"type": "object"}, picky)])
        found = protocol.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                 "params": {"name": "picky", "arguments": {"count": "lots"}, "_meta": meta()}})
        self.assertTrue(found["result"]["isError"])
        self.assertEqual(found["result"]["content"][0]["text"], "count must be a whole number")

    def test_notifications_are_never_answered(self):
        self.assertIsNone(self.protocol.handle({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                                "params": {"requestId": 1}}))


class TheHandshakeRevision(unittest.TestCase):
    def test_initialize_settles_the_version_asked_for_and_the_calls_after_it_carry_no_result_type(self):
        protocol = Protocol([a_tool()])
        session = Session()
        opened = protocol.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                                  "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                             "clientInfo": {"name": "claude-ai", "version": "0.1"}}}, session)
        self.assertEqual(opened["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(opened["result"]["capabilities"], {"tools": {"listChanged": False}})
        self.assertEqual(opened["result"]["serverInfo"]["name"], "compass")
        self.assertEqual(session.version, "2025-06-18")
        self.assertIsNone(protocol.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, session))
        listed = protocol.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, session)
        self.assertNotIn("resultType", listed["result"])
        self.assertEqual([t["name"] for t in listed["result"]["tools"]], ["echo"])

    def test_a_version_it_does_not_know_is_answered_with_the_newest_handshake_one(self):
        opened = Protocol([]).handle({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                                      "params": {"protocolVersion": "2099-01-01"}})
        self.assertEqual(opened["result"]["protocolVersion"], LEGACY[0])


class ThePipe(unittest.TestCase):
    def run_pipe(self, lines: list[dict]) -> list[dict]:
        reader = io.BytesIO(b"".join(json.dumps(line).encode("utf-8") + b"\n" for line in lines))
        writer = io.BytesIO()
        Pipe(Protocol([a_tool()]), reader, writer).run()
        return [json.loads(line) for line in writer.getvalue().decode("utf-8").splitlines()]

    def test_one_answer_a_line_for_every_request_and_none_for_a_notification(self):
        answers = self.run_pipe([
            {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "echo", "arguments": {"what": "é"}}},
        ])
        self.assertEqual(sorted(a["id"] for a in answers), [0, 1, 2])
        call = next(a for a in answers if a["id"] == 2)
        self.assertEqual(call["result"]["content"][0]["text"], "You asked é.")

    def test_a_line_that_is_not_json_is_answered_with_a_parse_error_and_the_pipe_carries_on(self):
        reader = io.BytesIO(b"this is not json\n" + json.dumps({"jsonrpc": "2.0", "id": 5, "method": "ping",
                                                                "params": {"_meta": meta()}}).encode() + b"\n")
        writer = io.BytesIO()
        Pipe(Protocol([]), reader, writer).run()
        answers = [json.loads(line) for line in writer.getvalue().decode().splitlines()]
        self.assertEqual(answers[0]["error"]["code"], -32700)
        self.assertEqual(answers[1]["id"], 5)


class TheCopyOfHisState(unittest.TestCase):
    def setUp(self):
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.his = self.root / "his" / "state"
        (self.his / "projects").mkdir(parents=True)
        (self.his / "market" / "index" / "listings").mkdir(parents=True)
        (self.his / "window" / "engine-profile").mkdir(parents=True)
        (self.his / "projects" / "projects.json").write_text('{"projects": []}', encoding="utf-8")
        (self.his / "market" / "recorder.lock").write_text("1", encoding="utf-8")
        (self.his / "market" / "index" / "listings" / "big.rows.jsonl").write_text("x" * 100, encoding="utf-8")
        (self.his / "window" / "engine-profile" / "cache").write_text("x", encoding="utf-8")
        (self.his / "window" / "last-looked.json").write_text("{}", encoding="utf-8")
        self.target = self.root / "copy" / "state"
        self.copy = StateCopy(self.his, self.target)

    def test_the_data_is_copied_and_the_caches_and_the_programs_own_files_are_not(self):
        self.assertEqual(self.copy.top_up(), 2)
        self.assertTrue((self.target / "projects" / "projects.json").is_file())
        self.assertTrue((self.target / "window" / "last-looked.json").is_file())
        self.assertFalse((self.target / "market" / "recorder.lock").exists())
        self.assertFalse((self.target / "market" / "index").exists())
        self.assertFalse((self.target / "window" / "engine-profile").exists())

    def test_a_file_is_copied_again_only_when_his_copy_changes(self):
        self.copy.top_up()
        # The window's code writes into the copy - a plan re-stamps the projects
        # file - and that must never make the top-up copy it again.
        (self.target / "projects" / "projects.json").write_text('{"projects": ["re-stamped"]}', encoding="utf-8")
        self.assertEqual(self.copy.top_up(), 0)
        self.assertIn("re-stamped", (self.target / "projects" / "projects.json").read_text(encoding="utf-8"))
        time.sleep(0.02)
        (self.his / "projects" / "projects.json").write_text('{"projects": ["his new one"]}', encoding="utf-8")
        self.assertEqual(self.copy.top_up("projects"), 1)
        self.assertIn("his new one", (self.target / "projects" / "projects.json").read_text(encoding="utf-8"))

    def test_nothing_is_ever_written_to_his_folder(self):
        before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.his.rglob("*") if p.is_file()}
        self.copy.top_up()
        (self.target / "projects" / "projects.json").write_text("changed in the copy", encoding="utf-8")
        self.copy.top_up()
        after = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.his.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


class TheCopyTakesOnlyTheNewTail(unittest.TestCase):
    """Block 43, section 1(k) (the facts' PART 7): a top-up re-copied whole files - the 20 MB drops record, the day's
    position files - up to every 30 s while he plays.  A file of his state that only grows now gives the copy its new
    tail alone, once the copy is seen to be the start of his file; a file written anew is copied whole."""

    def setUp(self):
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.his = self.root / "his" / "state"
        for folder in ("drops", "positions", "projects"):
            (self.his / folder).mkdir(parents=True)
        self.drops = self.his / "drops" / "drops.jsonl"
        self.day = self.his / "positions" / "2026-10-02.jsonl"
        self.drops.write_bytes(b"".join(b'{"id": "%d", "item": 19721}\n' % n for n in range(5000)))
        self.day.write_bytes(b'{"x": 1}\n' * 2000)
        (self.his / "projects" / "projects.json").write_text('{"projects": []}', encoding="utf-8")
        self.target = self.root / "copy" / "state"
        self.copy = StateCopy(self.his, self.target)
        self.copy.top_up()
        self.first = self.copy.bytes_copied

    def grow(self, path, data):
        time.sleep(0.02)
        with path.open("ab") as out:
            out.write(data)

    def test_the_append_only_files_are_named(self):
        for relative in (("drops", "drops.jsonl"), ("positions", "2026-10-02.jsonl"), ("positions", "game-sessions.jsonl"),
                         ("positions", "own", "CHINO-DESKTOP", "2026-10-02.jsonl"), ("karma", "2026-09-30.jsonl"),
                         ("drf", "raw", "DEDICATED-PC", "2026-09-27.log"), ("alerts", "log.jsonl")):
            self.assertTrue(StateCopy.append_only(relative), relative)
        for relative in (("projects", "projects.json"), ("positions", "latest.json"), ("market", "published-archive.jsonl"),
                         ("drops", "drops.jsonl.before-maps-filled-20260927-190403"), ("alerts", "alerts.json")):
            self.assertFalse(StateCopy.append_only(relative), relative)

    def test_a_grown_file_gives_the_copy_only_its_new_tail(self):
        new = b'{"id": "5000", "item": 24277}\n{"id": "5001", "item": 19976}\n'
        self.grow(self.drops, new)
        self.grow(self.day, b'{"x": 2}\n')
        self.assertEqual(2, self.copy.top_up())
        self.assertEqual(len(new) + 9, self.copy.bytes_copied - self.first, "the two tails, nothing more")
        self.assertEqual((2, 3), (self.copy.tails, self.copy.whole_copies))
        self.assertEqual(self.drops.read_bytes(), (self.target / "drops" / "drops.jsonl").read_bytes())
        self.assertEqual(self.day.read_bytes(), (self.target / "positions" / "2026-10-02.jsonl").read_bytes())

    def test_a_file_written_anew_is_copied_whole(self):
        time.sleep(0.02)
        # The map fill's way (27 September): every line written again, larger.
        self.drops.write_bytes(b"".join(b'{"id": "%d", "item": 19721, "map": 1517}\n' % n for n in range(5000)))
        self.assertEqual(1, self.copy.top_up())
        self.assertEqual(self.drops.stat().st_size, self.copy.bytes_copied - self.first)
        self.assertEqual(self.drops.read_bytes(), (self.target / "drops" / "drops.jsonl").read_bytes())

    def test_a_copy_the_door_wrote_into_is_copied_whole_again(self):
        with (self.target / "positions" / "2026-10-02.jsonl").open("ab") as out:
            out.write(b'{"x": "the copy\'s own"}\n')
        self.grow(self.day, b'{"x": 3}\n' * 10)
        self.copy.top_up()
        self.assertEqual(self.day.read_bytes(), (self.target / "positions" / "2026-10-02.jsonl").read_bytes())

    def test_a_file_that_is_not_append_only_is_copied_whole(self):
        time.sleep(0.02)
        (self.his / "projects" / "projects.json").write_text('{"projects": ["one more"]}', encoding="utf-8")
        self.copy.top_up()
        self.assertEqual((0, 4), (self.copy.tails, self.copy.whole_copies))


class TheHistoryStoreIsNeverCopied(unittest.TestCase):
    """Block 35, section 1 (the check of caffc04, Finding 1): his History run fills state\\market\\history
    with 9 to 14 GB in about 87,500 files; the door's copy must hold none of it and never walk it, and a
    file still being written (".writing") or set aside as damaged (".damaged-<time>") is never copied."""

    MADE = 10_000

    @classmethod
    def setUpClass(cls):
        cls.root = temp_root()
        cls.his = cls.root / "his" / "state"
        history = cls.his / "market" / "history"
        kinds = ("daily", "hourly", "minute", "raw")
        for kind in kinds:
            (history / kind).mkdir(parents=True)
        for n in range(cls.MADE):
            with open(history / kinds[n % 4] / f"{n}.jsonl.gz", "wb") as made:
                made.write(b"x")
        (history / "manifest.json").write_text("{}", encoding="utf-8")
        (cls.his / "projects").mkdir(parents=True)
        (cls.his / "projects" / "projects.json").write_text('{"projects": []}', encoding="utf-8")
        (cls.his / "projects" / "projects.json.writing").write_text("half", encoding="utf-8")
        (cls.his / "market" / "keyrows.jsonl.writing").write_text("half", encoding="utf-8")
        (cls.his / "trails").mkdir(parents=True)
        (cls.his / "trails" / "trails.json.damaged-20260929T230000Z").write_text("bad", encoding="utf-8")
        (cls.his / "trails" / "trails.json").write_text("{}", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, True)

    def setUp(self):
        self.target = Path(temp_root()) / "copy" / "state"
        self.addCleanup(shutil.rmtree, self.target.parent.parent, True)
        self.copy = StateCopy(self.his, self.target)

    def test_the_copy_holds_none_of_the_history_store(self):
        self.assertEqual(self.copy.top_up(), 2)                           # projects.json and trails.json
        self.assertFalse((self.target / "market" / "history").exists())
        held = sorted("/".join(p.relative_to(self.target).parts) for p in self.target.rglob("*") if p.is_file())
        self.assertEqual(["projects/projects.json", "trails/trails.json"], held)

    def test_the_top_up_never_enters_the_history_folder(self):
        from compass.mcp import world as world_module

        entered: list[str] = []
        real_walk = os.walk

        def walking(top, *args, **kwargs):
            for folder, dirs, files in real_walk(top, *args, **kwargs):
                entered.append(folder)
                yield folder, dirs, files

        stats: list[str] = []
        real_stat = Path.stat

        def stat(path, *args, **kwargs):
            stats.append(str(path))
            return real_stat(path, *args, **kwargs)

        with unittest.mock.patch.object(world_module.os, "walk", walking), \
                unittest.mock.patch.object(Path, "stat", stat):
            self.copy.top_up()
            self.copy.top_up()                                             # a second top-up, as every 30 s
            self.copy.top_up("market")                                     # and one asked by name
        history = os.path.normcase(str(self.his / "market" / "history"))
        self.assertTrue(entered)
        self.assertEqual([], [f for f in entered if os.path.normcase(f).startswith(history)])
        self.assertEqual([], [s for s in stats if os.path.normcase(s).startswith(history)])

    def test_a_file_being_written_or_set_aside_is_never_copied_anywhere(self):
        self.copy.top_up()
        self.assertFalse((self.target / "projects" / "projects.json.writing").exists())
        self.assertFalse((self.target / "market" / "keyrows.jsonl.writing").exists())
        self.assertFalse((self.target / "trails" / "trails.json.damaged-20260929T230000Z").exists())
        self.assertTrue((self.target / "trails" / "trails.json").is_file())

    def test_the_log_says_once_at_start_what_is_skipped(self):
        settings = make_settings(self.root / "his-world")
        (Path(settings.storage.state_directory) / "market" / "history" / "daily").mkdir(parents=True)

        class FakeState:
            loaded = True

            def __init__(self, settings):
                pass

            def load(self):
                pass

            def refresh_if_changed(self):
                return False

        said: list[str] = []

        class Log:
            def info(self, message, *args):
                said.append(message % args)

            warning = debug = info

        temp = self.root / "world-temp"
        temp.mkdir(exist_ok=True)
        world = World(settings, logger=Log(), scratch_root=temp, state_factory=FakeState, top_up_seconds=0.05)
        world.start()
        self.assertTrue(world.wait_ready(5))
        time.sleep(0.3)                                                    # several top-ups
        world.close()
        skips = [line for line in said if line.startswith("the copy of his state skips")]
        self.assertEqual(1, len(skips), said)
        # ...and the judged drop days, a window's and the door's (block 43, section 4): derived, never read here;
        # and the door's own copy of his state (block 44, section 1(b)): never copied into itself.
        self.assertEqual("the copy of his state skips folders=window\\engine-profile, window\\profile, "
                         "window\\browser-profile, market\\index, market\\history, drops\\judged, door\\judged, "
                         "door\\copy files=*.lock, *.pid, *.tmp, *.writing, *.damaged-* note=never copied, never "
                         "walked at a top-up", skips[0])


class TheWorld(unittest.TestCase):
    def setUp(self):
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root / "his")
        state = Path(self.settings.storage.state_directory)
        (state / "projects").mkdir(parents=True)
        (state / "projects" / "projects.json").write_text('{"projects": []}', encoding="utf-8")
        self.temp = self.root / "temp"
        self.temp.mkdir()

    def test_the_window_state_is_pointed_at_a_copy_with_no_key(self):
        made = []

        class FakeState:
            loaded = True

            def __init__(self, settings):
                made.append(settings)

            def load(self):
                pass

            def refresh_if_changed(self):
                return False

        world = World(self.settings, scratch_root=self.temp, state_factory=FakeState, top_up_seconds=0.05)
        world.start()
        self.assertTrue(world.wait_ready(5))
        settings = made[0]
        self.assertTrue(Path(settings.storage.state_directory).is_relative_to(self.temp))
        self.assertNotEqual(settings.storage.state_directory, self.settings.storage.state_directory)
        self.assertEqual(settings.reference.directory, self.settings.reference.directory)
        self.assertEqual(settings.storage.directory, self.settings.storage.directory)
        self.assertIsNone(settings.api_key)
        self.assertTrue((Path(settings.storage.state_directory) / "projects" / "projects.json").is_file())
        folder = world.folder
        self.assertEqual((folder / OWNER_FILE).read_text(encoding="utf-8"), str(os.getpid()))
        world.close()
        self.assertFalse(folder.exists())

    def test_a_folder_left_by_a_server_that_is_gone_is_removed_and_a_live_one_is_not(self):
        gone = self.temp / (PREFIX + "gone")
        gone.mkdir()
        (gone / OWNER_FILE).write_text("999999999", encoding="utf-8")
        live = self.temp / (PREFIX + "live")
        live.mkdir()
        (live / OWNER_FILE).write_text(str(os.getpid()), encoding="utf-8")
        removed = remove_abandoned(self.temp)
        self.assertEqual(removed, [gone])
        self.assertTrue(live.exists())

    def test_the_scratch_settings_move_every_place_the_window_writes(self):
        into = self.temp / "into"
        moved = scratch_settings(self.settings, into)
        self.assertTrue(Path(moved.storage.state_directory).is_relative_to(into))
        self.assertTrue(Path(moved.storage.gap_database).is_relative_to(into))
        self.assertTrue(Path(moved.logging.directory).is_relative_to(into))
        self.assertFalse(moved.storage.allow_delete)


class TheRegistration(unittest.TestCase):
    def test_the_command_is_registered(self):
        from compass.cli import build_parser

        parser = build_parser()
        args = parser.parse_args(["mcp"])
        self.assertEqual(args.func.__name__, "cmd_mcp")


if __name__ == "__main__":
    unittest.main()
