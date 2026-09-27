"""Phone 1, section 4's truth: a scratch door driven through the whole claude.ai flow.

    python tools/phone_truth_door.py --config <scratch settings> [--port 8871]

A real ``python -m compass door run`` on the scratch store (never port 8800, never
his store, no key), reached on 127.0.0.1 with the headers Tailscale Funnel passes
(Host and X-Forwarded-Host the public name, X-Forwarded-Proto https,
Tailscale-Funnel-Request ?1), by a client doing what the claude.ai connector
does: the 401 and its WWW-Authenticate, both metadata documents, dynamic client
registration, the authorization page with the one-time setup code and a new pass
phrase, the code for tokens with PKCE, initialize (2025-11-25, as Claude opens),
tools/list, one tools/call for each of his six questions with his question word
for word, the refresh (the old renewal token refused after), one call on the
current revision too; then five wrong pass phrases, which lock the login; then
the question log quoted, its bytes per question, and a search of every file the
door wrote for any token, the pass phrase, the setup code, every answer's words,
and his key.  Then the door is switched off and must end by itself.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PUBLIC = "dedicated-pc.tail1234.ts.net"
FUNNEL = {"Host": PUBLIC, "X-Forwarded-Host": PUBLIC, "X-Forwarded-Proto": "https",
          "X-Forwarded-For": "160.79.104.10", "Tailscale-Funnel-Request": "?1"}
REDIRECT = "https://claude.ai/api/mcp/auth_callback"
PHRASE = "the long way round from Lion's Arch"


class Client:
    def __init__(self, port: int) -> None:
        self.port = port
        self.steps: list[tuple[str, bool, str]] = []

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None,
                *, funnel: bool = True) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=300)
        sent = {**(FUNNEL if funnel else {}), **(headers or {})}
        connection.request(method, path, body=body, headers=sent)
        response = connection.getresponse()
        data = response.read()
        said = {k.lower(): v for k, v in response.getheaders()}
        connection.close()
        return response.status, said, data

    def step(self, name: str, ok: bool, said: str = "") -> bool:
        self.steps.append((name, bool(ok), said))
        print(f"  {'PASS' if ok else 'FAIL'}  {name}{': ' + said if said else ''}", flush=True)
        return ok


def form(fields: dict[str, str]) -> bytes:
    return urllib.parse.urlencode(fields).encode("utf-8")


def run(config: str, port: int) -> int:
    from compass.mcp.door import door_folder, read_door
    from gw2api.settings import load_settings
    from gw2api.storage import write_json_atomically

    env = {**os.environ, "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
           "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    settings = load_settings(config)
    if settings.api_key:
        raise SystemExit("the door truth runs with no key")
    state = Path(settings.storage.state_directory)
    folder = door_folder(state)
    if folder.exists():
        for name in ("door.json", "login.json", "questions.jsonl", "health.json"):
            (folder / name).unlink(missing_ok=True)
    made = subprocess.run([sys.executable, "-m", "compass", "--config", config, "door", "setup"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    lines = [l.strip() for l in made.stdout.splitlines() if l.strip()]
    code = next(l for l in lines if len(l.split()) == 8 and l.replace(" ", "").isalpha())
    data = read_door(state)
    data["port"] = port
    write_json_atomically(folder / "door.json", data)
    print(f"door set up on the scratch store: {folder}; port {port}")
    started = time.perf_counter()
    door = subprocess.Popen([sys.executable, "-m", "compass", "--config", config, "door", "run", "--quiet"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    client = Client(port)
    tokens: dict[str, str] = {}
    answers: list[str] = []
    try:
        for _ in range(600):
            health = {}
            try:
                health = json.loads((folder / "health.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            if health.get("doing") == "answering questions":
                break
            if door.poll() is not None:
                raise SystemExit(f"the door ended: {door.stderr.read().decode('utf-8', 'replace')[-2000:]}")
            time.sleep(0.5)
        print(f"door answering after {time.perf_counter() - started:.1f} s (pid {door.pid})")
        # 1. No login: the 401 names where to log in, by the public address.
        status, headers, body = client.request("POST", "/mcp", json.dumps(
            {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}}).encode(),
            {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
        challenge = headers.get("www-authenticate", "")
        client.step("401 without a login, WWW-Authenticate naming the public metadata", status == 401 and
                    f'resource_metadata="https://{PUBLIC}/.well-known/oauth-protected-resource/mcp"' in challenge,
                    f"{status} {challenge}")
        status, _, body = client.request("GET", "/.well-known/oauth-protected-resource/mcp")
        resource = json.loads(body)
        client.step("protected resource metadata by the public address", status == 200 and
                    resource.get("resource") == f"https://{PUBLIC}/mcp" and
                    resource.get("authorization_servers") == [f"https://{PUBLIC}"], json.dumps(resource))
        status, _, body = client.request("GET", "/.well-known/oauth-authorization-server")
        server = json.loads(body)
        client.step("authorization server metadata: issuer, S256, public clients, registration",
                    status == 200 and server.get("issuer") == f"https://{PUBLIC}"
                    and server.get("code_challenge_methods_supported") == ["S256"]
                    and "none" in server.get("token_endpoint_auth_methods_supported", [])
                    and server.get("registration_endpoint") == f"https://{PUBLIC}/register",
                    f"issuer {server.get('issuer')}")
        # 2. Dynamic client registration, as the connector does it.
        status, _, body = client.request("POST", "/register", json.dumps({
            "client_name": "Claude", "redirect_uris": [REDIRECT], "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "none", "application_type": "web"}).encode(),
            {"Content-Type": "application/json"})
        registered = json.loads(body)
        client_id = registered.get("client_id", "")
        client.step("dynamic client registration", status == 201 and client_id.startswith("compass-"),
                    f"{status} client {client_id[:14]}...")
        # 3. The authorization page: the setup code, then a pass phrase chosen once.
        verifier = secrets.token_urlsafe(48)
        challenge_code = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        wanted = {"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
                  "code_challenge": challenge_code, "code_challenge_method": "S256", "state": "claude-state-1",
                  "resource": f"https://{PUBLIC}/mcp", "scope": "compass"}
        status, _, body = client.request("GET", "/authorize?" + urllib.parse.urlencode(wanted))
        client.step("the login page asks for the setup code first", status == 200 and b"Setup code" in body)
        status, headers, _ = client.request("POST", "/authorize", form({
            **wanted, "action": "set", "setup_code": code.upper().replace(" ", "-"), "pass_phrase": PHRASE,
            "again": PHRASE}), {"Content-Type": "application/x-www-form-urlencoded"})
        location = headers.get("location", "")
        back = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(location).query))
        client.step("setup code and a new pass phrase: back to Claude with a code, the state and the issuer",
                    status == 302 and location.startswith(REDIRECT) and back.get("state") == "claude-state-1"
                    and back.get("iss") == f"https://{PUBLIC}" and bool(back.get("code")), f"{status}")
        # 4. The code for tokens, with the verifier and the resource.
        status, _, body = client.request("POST", "/token", form({
            "grant_type": "authorization_code", "code": back.get("code", ""), "redirect_uri": REDIRECT,
            "client_id": client_id, "code_verifier": verifier, "resource": f"https://{PUBLIC}/mcp"}),
            {"Content-Type": "application/x-www-form-urlencoded"})
        issued = json.loads(body)
        tokens["access 1"], tokens["refresh 1"] = issued.get("access_token", ""), issued.get("refresh_token", "")
        client.step("tokens for the code (PKCE, resource)", status == 200 and bool(tokens["access 1"])
                    and issued.get("token_type") == "Bearer", f"{status}, lasts {issued.get('expires_in')} s")
        # 5. The questions, the way the Claude app opens: initialize, then calls in the session.
        bearer = {"Authorization": f"Bearer {tokens['access 1']}", "Content-Type": "application/json",
                  "Accept": "application/json, text/event-stream"}
        status, headers, body = client.request("POST", "/mcp", json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-11-25", "capabilities": {},
                "clientInfo": {"name": "claude-ai", "version": "0.1.0"}}}).encode(), bearer)
        session = headers.get("mcp-session-id", "")
        init = json.loads(body)
        client.step("initialize (2025-11-25, as Claude opens)", status == 200 and bool(session)
                    and init.get("result", {}).get("protocolVersion") == "2025-11-25", f"session {session[:8]}...")
        bearer = {**bearer, "Mcp-Session-Id": session, "MCP-Protocol-Version": "2025-11-25"}
        status, _, _ = client.request("POST", "/mcp", json.dumps(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}).encode(), bearer)
        client.step("notifications/initialized accepted", status == 202, str(status))
        status, _, body = client.request("POST", "/mcp", json.dumps(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}).encode(), bearer)
        listed = [t["name"] for t in json.loads(body)["result"]["tools"]]
        client.step("tools/list", status == 200 and len(listed) == 18, f"{len(listed)} tools: {', '.join(listed)}")
        from tools.phone_truth_six import SIX

        for number, words_of_his, tool, arguments in SIX:
            begun = time.perf_counter()
            status, _, body = client.request("POST", "/mcp", json.dumps({
                "jsonrpc": "2.0", "id": 10 + int(number), "method": "tools/call",
                "params": {"name": tool, "arguments": {**arguments, "question": words_of_his}}}).encode(), bearer)
            result = json.loads(body).get("result", {})
            spoken = (result.get("content") or [{}])[0].get("text", "")
            answers.append(spoken)
            answers.extend(str(r) for r in (result.get("structuredContent") or {}).get("rows") or [] if r)
            client.step(f"question ({number}) through the door", status == 200 and not result.get("isError")
                        and bool(spoken), f"{time.perf_counter() - begun:.1f} s: {spoken[:160]}")
        # 6. The refresh: a new pair, the old renewal token refused after.
        status, _, body = client.request("POST", "/token", form({
            "grant_type": "refresh_token", "refresh_token": tokens["refresh 1"], "client_id": client_id}),
            {"Content-Type": "application/x-www-form-urlencoded"})
        again = json.loads(body)
        tokens["access 2"], tokens["refresh 2"] = again.get("access_token", ""), again.get("refresh_token", "")
        client.step("refresh", status == 200 and tokens["access 2"] not in ("", tokens["access 1"]), str(status))
        status, _, body = client.request("POST", "/token", form({
            "grant_type": "refresh_token", "refresh_token": tokens["refresh 1"], "client_id": client_id}),
            {"Content-Type": "application/x-www-form-urlencoded"})
        client.step("the old renewal token is refused after the refresh", status == 400 and
                    json.loads(body).get("error") == "invalid_grant", f"{status} {body.decode()[:60]}")
        # 7. One call on the current revision too, with its headers.
        current = {"Authorization": f"Bearer {tokens['access 2']}", "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2026-07-28",
                   "Mcp-Method": "tools/call", "Mcp-Name": "account"}
        status, headers, body = client.request("POST", "/mcp", json.dumps({
            "jsonrpc": "2.0", "id": 30, "method": "tools/call", "params": {
                "name": "account", "arguments": {"area": "wallet", "filter": "Karma",
                                                 "question": "how much karma do i have?"},
                "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                          "io.modelcontextprotocol/clientCapabilities": {}}}}).encode(), current)
        modern = json.loads(body).get("result", {})
        client.step("a call on the current revision (2026-07-28) with the new token", status == 200 and
                    modern.get("resultType") == "complete" and "mcp-session-id" not in headers,
                    (modern.get("content") or [{}])[0].get("text", "")[:100])
        # 8. Five wrong pass phrases lock the login; the right one is then refused too.
        verifier2 = secrets.token_urlsafe(48)
        wanted2 = {**wanted, "state": "claude-state-2", "code_challenge": base64.urlsafe_b64encode(
            hashlib.sha256(verifier2.encode()).digest()).decode().rstrip("=")}
        said = []
        for attempt in range(5):
            status, _, _ = client.request("POST", "/authorize", form({
                **wanted2, "action": "login", "pass_phrase": f"not it {attempt}"}),
                {"Content-Type": "application/x-www-form-urlencoded"})
            said.append(status)
        status, _, body = client.request("POST", "/authorize", form({**wanted2, "action": "login", "pass_phrase": PHRASE}),
                                         {"Content-Type": "application/x-www-form-urlencoded"})
        client.step("five wrong pass phrases lock the login, and the right one is refused while locked",
                    said[:4] == [401] * 4 and said[4] == 423 and status == 423,
                    f"{said} then {status}: {re.sub('<[^>]+>', ' ', body.decode())[-160:].strip()}")
    finally:
        # 9. Off: the door ends by itself within its beat.
        subprocess.run([sys.executable, "-m", "compass", "--config", config, "door", "off"], cwd=ROOT, env=env,
                       capture_output=True, timeout=60)
        off = time.perf_counter()
        try:
            door.wait(timeout=60)
            client.step("switched off: the door ended by itself", True, f"in {time.perf_counter() - off:.1f} s")
        except subprocess.TimeoutExpired:
            door.kill()
            client.step("switched off: the door ended by itself", False, "killed after 60 s")
    # 10. The question log.
    log_path = folder / "questions.jsonl"
    lines = log_path.read_text(encoding="utf-8").splitlines() if log_path.is_file() else []
    print(f"THE QUESTION LOG {log_path} - {len(lines)} lines, {log_path.stat().st_size if lines else 0:,} bytes:")
    for raw in lines:
        print(f"  {len(raw.encode('utf-8')) + 1:>4} bytes  {raw}")
    six = [json.loads(l) for l in lines[:6]]
    per = [len(l.encode("utf-8")) + 1 for l in lines[:6]]
    client.step("six lines for his six questions, each with his words", len(six) == 6 and
                all(l.get("question") for l in six), f"bytes per question {per}, average {sum(per) / max(1, len(per)):.0f}")
    # 11. Nothing the log or any door file holds is a token, the pass phrase, the setup code or an answer.
    wrote = [p for p in folder.iterdir() if p.is_file()]
    logs = Path(settings.logging.directory)
    wrote += [p for p in logs.rglob("*") if p.is_file()] if logs.is_dir() else []
    secrets_said = {**tokens, "the pass phrase": PHRASE, "the setup code": code}
    found = []
    for path in wrote:
        text = path.read_text(encoding="utf-8", errors="replace")
        for what, secret in secrets_said.items():
            if secret and secret in text:
                found.append(f"{what} in {path.name}")
    text = log_path.read_text(encoding="utf-8") if log_path.is_file() else ""
    leaked = [a[:60] for a in answers if len(a) > 20 and a in text]
    client.step("no token, pass phrase or setup code in any file the door wrote",
                not found, f"{len(wrote)} files searched; {found or 'none'}")
    client.step("no answer in the question log", not leaked,
                f"{len(answers)} spoken answers and rows searched; {leaked or 'none'}")
    from compass.keyguard import hits, real_keys

    keys = real_keys()
    key_hits = hits(wrote, keys) if keys else []
    client.step("no part of his key in any file the door wrote", not key_hits,
                f"{len(wrote)} files; {'no key on this PC to compare' if not keys else f'{len(key_hits)} hits'}")
    failed = [s for s in client.steps if not s[1]]
    print(f"{len(client.steps) - len(failed)} of {len(client.steps)} steps pass")
    return 0 if not failed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--port", type=int, default=8871)
    args = parser.parse_args()
    if args.port in (8800, 41326, 41327):
        raise SystemExit("never his door's port")
    return run(args.config, args.port)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
