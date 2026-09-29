"""(C11.1) The door: the question server over HTTP, behind a login, on this computer only.

``python -m compass door setup`` turns it on in its own file and prints a
one-time setup code.  The login page asks for that code before a pass phrase
can be set, sets the pass phrase once, and afterwards asks for the pass phrase
only.  Five wrong tries in a minute lock it for ten minutes.  A login is an
OAuth 2.1 authorization code with PKCE; its tokens last 30 days, renew, and are
all ended by a change of pass phrase.  Every question is logged by tool and
client, never by answer.  The puller's keeper opens the door when its file says
on and closes it when it says off, and the health window has a row for it.

Everything here runs on a scratch store and a free port on 127.0.0.1.
"""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import http.client
import json
import re
import secrets
import shutil
import socket
import threading
import time
import unittest
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from compass import health
from compass.mcp import door as door_module
from compass.mcp.door import (LOCK_SECONDS, SETUP_CODE_WORDS, WORDS, Login, door_folder, open_door, read_door,
                              setup, setup_code_matches, switch)
from compass.mcp.protocol import MODERN, Protocol, Tool
from compass.processes import Running

from tests.compass_support import make_settings, temp_root

REDIRECT = "https://claude.ai/api/mcp/auth_callback"
PHRASE = "a long walk to Lion's Arch"


def meta() -> dict:
    return {"io.modelcontextprotocol/protocolVersion": MODERN, "io.modelcontextprotocol/clientCapabilities": {},
            "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"}}


def a_free_port() -> int:
    """A port the OS has just handed out, for a door of this test's own.

    ``door.json`` cannot say 0 and mean "ask the OS": ``port_of`` reads 0 as
    "not set" and falls through to ``DEFAULT_PORT``, which is the port a real
    door listens on.  A test that took it would fight the owner's own door and
    any second copy of this suite.
    """
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


class TheSetupCode(unittest.TestCase):
    def setUp(self) -> None:
        self.state = temp_root() / "state"
        self.addCleanup(shutil.rmtree, self.state.parent, True)

    def test_setup_turns_the_door_on_and_keeps_only_the_codes_hash(self) -> None:
        code = setup(self.state)
        words = code.split()
        self.assertEqual(SETUP_CODE_WORDS, len(words))
        self.assertTrue(all(w in WORDS for w in words))
        written = read_door(self.state)
        self.assertTrue(written["on"])
        self.assertEqual(8800, written["port"])
        self.assertNotIn(code, json.dumps(written), "the code itself is never written down")
        self.assertEqual({"salt", "rounds", "hash", "expires_at"}, set(written["setup_code"]))

    def test_the_code_as_typed_on_a_phone_matches_and_a_wrong_or_old_one_does_not(self) -> None:
        code = setup(self.state)
        self.assertEqual("", setup_code_matches(self.state, code))
        self.assertEqual("", setup_code_matches(self.state, "  " + code.upper().replace(" ", "-") + " "))
        self.assertEqual("That is not the setup code.", setup_code_matches(self.state, "acorn " * 8))
        later = _dt.datetime.now(tz=_dt.timezone.utc) + _dt.timedelta(hours=25)
        self.assertIn("expired", setup_code_matches(self.state, code, now=later))

    def test_on_and_off_flip_the_file_and_need_setup_first(self) -> None:
        self.assertFalse(switch(self.state, True), "nothing to switch before setup")
        setup(self.state)
        self.assertTrue(switch(self.state, False))
        self.assertFalse(read_door(self.state)["on"])
        self.assertTrue(switch(self.state, True))
        self.assertTrue(read_door(self.state)["on"])


class ADoorOnAFreePort(unittest.TestCase):
    """The real handler, a real socket, a scratch store and a one-tool protocol."""

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.state = self.root / "state"
        self.code = setup(self.state)
        self.asked: list[dict] = []

        def echo(arguments: dict) -> dict:
            self.asked.append(dict(arguments))
            return {"spoken": "The secret answer is forty two.", "rows": [{"answer": 42}]}

        protocol = Protocol([Tool("whats_next_today", "What do I do today", "", {"type": "object"}, echo)])
        self.clock = Clock()
        self.server, self.door = open_door(protocol, self.state, port=0, clock=self.clock)
        self.port = self.door.port
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    # -- a small client --------------------------------------------------------

    def request(self, method: str, path: str, body: Any = None, headers: dict | None = None,
                form: dict | None = None) -> tuple[int, dict, str]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = dict(headers or {})
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        text = response.read().decode("utf-8")
        found = {k.lower(): v for k, v in response.getheaders()}
        connection.close()
        return response.status, found, text

    def register(self) -> str:
        status, _, text = self.request("POST", "/register", {"client_name": "Claude", "redirect_uris": [REDIRECT]})
        self.assertEqual(201, status, text)
        return json.loads(text)["client_id"]

    def authorize(self, client_id: str, challenge: str, **form: str) -> tuple[int, dict, str]:
        base = {"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "state": "xyz",
                "code_challenge": challenge, "code_challenge_method": "S256", "resource": self.base + "/mcp",
                "scope": "compass"}
        base.update(form)
        return self.request("POST", "/authorize", form=base)

    @staticmethod
    def pkce() -> tuple[str, str]:
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        return verifier, challenge

    def log_in(self, *, set_first: bool = True) -> dict:
        client_id = self.register()
        verifier, challenge = self.pkce()
        if set_first:
            status, found, text = self.authorize(client_id, challenge, action="set", setup_code=self.code,
                                                 pass_phrase=PHRASE, again=PHRASE)
        else:
            status, found, text = self.authorize(client_id, challenge, action="login", pass_phrase=PHRASE)
        self.assertEqual(302, status, text)
        back = urllib.parse.parse_qs(urllib.parse.urlsplit(found["location"]).query)
        self.assertEqual(["xyz"], back["state"])
        self.assertEqual([self.base], back["iss"])
        status, _, text = self.request("POST", "/token", form={
            "grant_type": "authorization_code", "code": back["code"][0], "redirect_uri": REDIRECT,
            "client_id": client_id, "code_verifier": verifier, "resource": self.base + "/mcp"})
        self.assertEqual(200, status, text)
        issued = json.loads(text)
        issued["client_id"] = client_id
        return issued

    def call(self, token: str, name: str = "whats_next_today", **headers: str) -> tuple[int, dict, str]:
        message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": name, "arguments": {}, "_meta": meta()}}
        sent = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": MODERN, "Mcp-Method": "tools/call", "Mcp-Name": name}
        sent.update(headers)
        return self.request("POST", "/mcp", message, sent)

    # -- the truths ------------------------------------------------------------------

    def test_without_a_token_it_is_refused_in_the_protocols_words_and_no_tool_runs(self) -> None:
        status, found, text = self.call("")
        self.assertEqual(401, status)
        self.assertIn(f'resource_metadata="{self.base}/.well-known/oauth-protected-resource/mcp"',
                      found["www-authenticate"])
        self.assertEqual("2.0", json.loads(text)["jsonrpc"])
        self.assertEqual([], self.asked)
        status, found, _ = self.call("not-a-token")
        self.assertEqual(401, status)
        self.assertIn('error="invalid_token"', found["www-authenticate"])
        self.assertEqual([], self.asked)

    def test_it_says_where_to_log_in(self) -> None:
        _, _, text = self.request("GET", "/.well-known/oauth-protected-resource/mcp")
        self.assertEqual({"resource": self.base + "/mcp", "authorization_servers": [self.base]},
                         {k: json.loads(text)[k] for k in ("resource", "authorization_servers")})
        _, _, text = self.request("GET", "/.well-known/oauth-authorization-server")
        server = json.loads(text)
        self.assertEqual(["S256"], server["code_challenge_methods_supported"])
        self.assertEqual(self.base + "/register", server["registration_endpoint"])

    def test_a_pass_phrase_needs_the_setup_code_first_and_is_set_only_once(self) -> None:
        client_id = self.register()
        _, challenge = self.pkce()
        status, _, text = self.request("GET", "/authorize?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
            "code_challenge": challenge, "code_challenge_method": "S256"}))
        self.assertEqual(200, status)
        self.assertIn("Setup code", text)
        status, _, text = self.authorize(client_id, challenge, action="set", setup_code="acorn " * 8,
                                         pass_phrase=PHRASE, again=PHRASE)
        self.assertEqual(401, status)
        self.assertIn("That is not the setup code.", text)
        self.assertFalse(Login(door_folder(self.state)).has_pass_phrase)
        self.log_in()
        status, _, text = self.authorize(client_id, challenge, action="set", setup_code=self.code,
                                         pass_phrase="another one entirely", again="another one entirely")
        self.assertEqual(409, status)
        self.assertIn("already set", text)

    def test_the_full_flow_answers_and_the_log_holds_the_question_but_never_the_answer(self) -> None:
        issued = self.log_in()
        status, _, text = self.call(issued["access_token"])
        self.assertEqual(200, status, text)
        self.assertEqual("The secret answer is forty two.", json.loads(text)["result"]["content"][0]["text"])
        lines = (door_folder(self.state) / "questions.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(1, len(lines))
        said = json.loads(lines[0])
        self.assertEqual(("whats_next_today", "Claude"), (said["tool"], said["client"]))
        self.assertNotIn("forty two", lines[0])
        # The times - UTC and this PC's own (block 34, section 11i; the DR2 check, Finding 11: its "local" held
        # 10:43:42) - the seconds taken and the random client id can hold any digits; the answer's may not.
        kept = {key: value for key, value in said.items() if key not in ("at", "local", "seconds", "client_id")}
        self.assertNotIn("42", json.dumps(kept))

    def test_the_headers_must_match_the_body(self) -> None:
        issued = self.log_in()
        status, _, text = self.call(issued["access_token"], **{"Mcp-Name": "where_am_i"})
        self.assertEqual(400, status)
        self.assertEqual(-32020, json.loads(text)["error"]["code"])
        self.assertEqual([], self.asked)

    def test_a_handshake_client_gets_a_session(self) -> None:
        issued = self.log_in()
        status, found, text = self.request("POST", "/mcp", {
            "jsonrpc": "2.0", "id": 0, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "c"}}},
            {"Authorization": f"Bearer {issued['access_token']}"})
        self.assertEqual(200, status, text)
        self.assertTrue(found.get("mcp-session-id"))
        self.assertEqual("2025-06-18", json.loads(text)["result"]["protocolVersion"])

    def test_five_wrong_pass_phrases_lock_the_page_for_ten_minutes(self) -> None:
        self.log_in()
        client_id = self.register()
        _, challenge = self.pkce()
        answers = [self.authorize(client_id, challenge, action="login", pass_phrase=f"wrong {n}")
                   for n in range(5)]
        self.assertEqual([401, 401, 401, 401, 423], [a[0] for a in answers])
        self.assertIn("locked for 10 minutes", answers[-1][2])
        status, _, text = self.authorize(client_id, challenge, action="login", pass_phrase=PHRASE)
        self.assertEqual(423, status, "the right pass phrase is refused while it is locked")
        self.clock.now += LOCK_SECONDS + 1
        status, _, _ = self.authorize(client_id, challenge, action="login", pass_phrase=PHRASE)
        self.assertEqual(302, status)

    def test_a_renewal_hands_out_a_new_pair_and_the_old_renewal_stops_working(self) -> None:
        issued = self.log_in()
        form = {"grant_type": "refresh_token", "refresh_token": issued["refresh_token"],
                "client_id": issued["client_id"]}
        status, _, text = self.request("POST", "/token", form=form)
        self.assertEqual(200, status, text)
        renewed = json.loads(text)
        self.assertEqual(30 * 86400, renewed["expires_in"])
        self.assertEqual(200, self.call(renewed["access_token"])[0])
        self.assertEqual(400, self.request("POST", "/token", form=form)[0])

    def test_tokens_expire_after_thirty_days(self) -> None:
        issued = self.log_in()
        self.clock.now += 30 * 86400 + 1
        self.assertEqual(401, self.call(issued["access_token"])[0])

    def test_changing_the_pass_phrase_ends_every_login(self) -> None:
        issued = self.log_in()
        self.assertEqual(200, self.call(issued["access_token"])[0])
        status, _, text = self.request("POST", "/pass-phrase", form={"old": PHRASE, "new": "a brand new phrase",
                                                                      "again": "a brand new phrase"})
        self.assertEqual(200, status, text)
        self.assertEqual(401, self.call(issued["access_token"])[0], "the old token is refused")

    def test_a_page_on_another_site_cannot_ask(self) -> None:
        issued = self.log_in()
        status, _, _ = self.call(issued["access_token"], Origin="https://evil.example")
        self.assertEqual(403, status)
        self.assertEqual([], self.asked)

    def test_only_127_0_0_1_is_listened_on(self) -> None:
        self.assertEqual("127.0.0.1", self.server.server_address[0])


class TheDoorProcess(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)

    def test_closed_it_does_nothing_and_listens_nowhere(self) -> None:
        from compass.mcp import run_door

        with mock.patch("compass.mcp.World") as world:
            self.assertEqual(0, run_door(self.settings))
        world.assert_not_called()

    def test_switched_off_it_closes_its_port_by_itself(self) -> None:
        from compass.mcp import run_door

        setup(self.state)
        fake = mock.MagicMock(loaded=True)
        fake.state.stage = "ready"
        data = read_door(self.state)
        data["port"] = mine = a_free_port()
        (door_folder(self.state) / "door.json").write_text(json.dumps(data), encoding="utf-8")
        with mock.patch("compass.mcp.World", return_value=fake):
            runner = threading.Thread(target=run_door, args=(self.settings,), kwargs={"beat_seconds": 0.05})
            runner.start()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not door_module.read_health(self.state).get("alive"):
                time.sleep(0.05)
            beat = door_module.read_health(self.state)
            self.assertTrue(beat.get("alive"))
            port = beat["port"]
            self.assertEqual(mine, port, "the door listened on its own port, not the default one")
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            connection.request("GET", "/.well-known/oauth-authorization-server")
            self.assertEqual(200, connection.getresponse().status)
            connection.close()
            switch(self.state, False)
            runner.join(timeout=5)
        self.assertFalse(runner.is_alive())
        self.assertFalse(door_module.read_health(self.state)["alive"])
        with self.assertRaises(OSError):
            http.client.HTTPConnection("127.0.0.1", port, timeout=2).request("GET", "/")
        fake.close.assert_called_once()


class WhetherTheDoorIsRunning(unittest.TestCase):
    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)

    def test_a_stale_heartbeat_is_not_believed(self) -> None:
        from compass.cli import door_running

        setup(self.state)
        door_module.write_health(self.state, port=8800, doing="answering questions")
        beat = door_module.read_health(self.state)
        later = _dt.datetime.fromisoformat(beat["written_at"]) + _dt.timedelta(minutes=5)
        with mock.patch("compass.processes.look_at", return_value=Running(beat["pid"])):
            self.assertIsNone(door_running(self.settings, now=later))


class TheHealthRow(unittest.TestCase):
    NOW = _dt.datetime(2026, 9, 16, 18, 0, tzinfo=_dt.timezone.utc)

    def setUp(self) -> None:
        self.root = temp_root()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.settings = make_settings(self.root)
        self.state = Path(self.settings.storage.state_directory)

    def row(self, running: bool = True) -> dict:
        with mock.patch.object(health, "look_at", lambda pid: Running(pid) if running and pid else None):
            return health._door_row(self.settings, self.NOW).to_dict()

    def beat(self, **over: Any) -> None:
        body = {"alive": True, "pid": 777, "port": 8800, "doing": "answering questions",
                "written_at": (self.NOW - _dt.timedelta(seconds=10)).isoformat(), "last_question": None}
        body.update(over)
        door_folder(self.state).mkdir(parents=True, exist_ok=True)
        (door_folder(self.state) / "health.json").write_text(json.dumps(body), encoding="utf-8")

    def test_never_set_up_reads_closed(self) -> None:
        row = self.row()
        self.assertEqual(("closed", "closed", False), (row["chip"], row["saying"], row["problem"]))

    def test_switched_off_reads_closed(self) -> None:
        setup(self.state)
        switch(self.state, False)
        self.beat()
        self.assertEqual("closed", self.row()["saying"])

    def test_open_and_never_asked_is_waiting_for_the_tunnel(self) -> None:
        setup(self.state)
        self.beat()
        row = self.row()
        self.assertEqual("open on this PC, port 8800; waiting for the tunnel", row["saying"])
        self.assertFalse(row["problem"])

    def test_open_and_asked_names_the_last_question(self) -> None:
        setup(self.state)
        self.beat(last_question={"at": "2026-09-16T17:42:00+00:00", "tool": "where_am_i", "client": "Claude"})
        clock = _dt.datetime.fromisoformat("2026-09-16T17:42:00+00:00").astimezone().strftime("%H:%M")
        self.assertEqual(f"open; last question at {clock} from Claude", self.row()["saying"])

    def test_on_but_not_running_is_a_fault_and_says_how_to_mend_it(self) -> None:
        setup(self.state)
        self.beat()
        row = self.row(running=False)
        self.assertTrue(row["problem"])
        self.assertIn("python -m compass door run", " ".join(row["notes"]))

    def test_the_window_carries_the_row(self) -> None:
        with mock.patch.object(health, "_recorder_row", lambda s, n: health.Row("recorder", "r", health.Chip("alive"))), \
                mock.patch.object(health, "_puller_row", lambda s, n: health.Row("puller", "p", health.Chip("ok"))), \
                mock.patch.object(health, "_refresh_row", lambda s, n: health.Row("refresh", "f", health.Chip("ok"))), \
                mock.patch.object(health, "_data_cells", lambda s, n: []), \
                mock.patch.object(health, "nas_backups", lambda *a, **k: ({}, "")), \
                mock.patch.object(health, "task_info", lambda name: {}), \
                mock.patch.object(health, "_recording_row", lambda *a, **k: health.Row("recording", "x", health.Chip("ok"))), \
                mock.patch.object(health, "_backup_row", lambda *a, **k: health.Row("backup", "x", health.Chip("ok"))), \
                mock.patch.object(health, "_combine_row", lambda *a, **k: health.Row("combine", "x", health.Chip("ok"))):
            found = health.picture(self.settings, now=self.NOW, fresh=True)
        self.assertEqual("Door", found["programs"][-1]["name"])
        self.assertEqual("closed", found["programs"][-1]["saying"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
