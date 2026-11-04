"""The door: the same questions over HTTP, behind a login, on this computer only.

The pipe serves the Claude app on this computer.  The door serves the claude.ai
site and its phone app, which cannot start a program here.  It listens on
127.0.0.1 and nowhere else; reaching it from outside is a tunnel the owner adds
himself, later, and nothing here writes, installs or starts one.

It is on when ``state/door/door.json`` says so, and nothing in the settings file
changes.  ``python -m compass door setup``, run by the owner, writes that file
and prints a one-time setup code; ``door on`` and ``door off`` flip it; ``door
status`` says what the files say.  ``door run`` is the process; nothing starts it
by itself yet (a no-window launcher kept by the puller is waiting on the owner's
go), and it closes itself within ten seconds of the door being switched off.

Every question is behind the login the protocol asks of a remote server and the
claude.ai connector expects: OAuth 2.1, dynamic client registration, an
authorization code with PKCE, and one user - the owner.

* The login page first asks for the setup code, and then lets him set a pass
  phrase once.  A second setting is refused.
* After that it asks for the pass phrase only.  Five wrong tries in a minute
  lock it for ten minutes.
* A login lasts 30 days and renews itself; each renewal hands out a new renewal
  token and the old one stops working.
* Changing the pass phrase - on the page, with the old one - ends every login.
* The key to the game's API never leaves this computer, and every tool only reads.

Its files, beside his state and never in the repo, and nothing else:

* ``door.json``      - on or off, the port, the setup code's hash and expiry;
* ``login.json``     - the pass phrase's salted hash, the registered clients,
                       and the logins, each kept only as a hash;
* ``questions.jsonl`` - one text line per look-up: when (UTC and his own clock),
                       which look-up, what it looked for, where the answer came
                       from and how old it was, how long it took, how many rows,
                       which login, and his question in his own words - never an
                       answer, never the key, never a token (phone 1, section 4);
* ``health.json``    - alive, what it is doing, the last question;
* ``judged``         - a folder: the drop days the door has judged, kept between its starts (block 43, section 4; his
                       248): the door's own files, derived and never a record kind, under the code that judged
                       them (``code.json``) and made again after an install (``world.keep_for_this_code``).
"""

from __future__ import annotations

from ..words import counted

import base64
import datetime as _dt
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from gw2api.storage import write_json_atomically

from .protocol import (INVALID_PARAMS, METHOD_NOT_FOUND, UNSUPPORTED_VERSION, META_VERSION, Protocol,
                       Session, error, is_modern)

HEADER_MISMATCH = -32020
MISSING_CAPABILITY = -32021

DEFAULT_PORT = 8800
SCOPE = "compass"
LOGIN_DAYS = 30
CODE_SECONDS = 300
SETUP_CODE_HOURS = 24
SETUP_CODE_WORDS = 8
WRONG_TRIES = 5
WRONG_WINDOW_SECONDS = 60
LOCK_SECONDS = 600
PASS_PHRASE_SHORTEST = 8
HASH_ROUNDS = 240_000
MOST_CLIENTS = 50
MOST_BODY = 1_000_000

#: Where a request from a web page may come from.  A request from no page at
#: all - the claude.ai servers, a script - carries no Origin and goes on to the
#: login check.
ALLOWED_ORIGINS = ("https://claude.ai", "https://claude.com")

#: The words a setup code is made of: short, common, unmistakable when typed on
#: a phone.  256 of them, so eight make a code of 64 bits.
WORDS = tuple("""
acorn amber anchor apple arrow aspen autumn badge bakery bamboo banner barley basket beacon beetle bell
berry birch biscuit blanket bloom bolt bonfire border bottle boulder bramble breeze brick bridge bronze brook
bucket buckle bugle butter button cabin cactus camel candle canoe canyon carpet carrot castle cedar cellar chalk
cherry chess chimney cider cinder circle clover cobalt comet compass copper coral cotton cradle crane crater
cricket crown crystal cupboard dagger daisy dawn delta desert diamond dolphin dragon drum dune eagle echo
ember falcon feather fern ferry fiddle field flame flint forest fossil fountain fox galaxy garden garnet
geyser ginger glacier glove goblet granite grape gravel harbor harp hazel heron hickory hill honey horizon
iris island ivory jacket jade jasmine jewel juniper kettle kingdom kite ladder lagoon lantern lark lava
lemon lily linen lion lizard maple marble market meadow melon mill mint mirror moss mountain mulberry
nectar needle nest nickel oak oasis ocean olive onyx orbit orchard otter owl paddle palace panther parrot
pearl pebble pepper pine planet plum pocket pond poppy prairie pumpkin quartz quill rabbit raven reef
ribbon ridge river robin rocket saddle saffron salmon sandal satchel scarf seal shadow shell shield silver
sparrow spice spider spruce squirrel star stone storm summit sunset swan tablet teapot thistle thunder tiger
timber topaz torch tower trail tulip tunnel turtle valley velvet violet volcano walnut walrus willow window
winter wizard wolf wren yarrow zebra zephyr zinc badger basil cobble dove elk fable gecko hollow
igloo jungle kayak koala lotus magnet nutmeg opal pagoda quiver sequoia tundra umbrella vessel
""".split())

_HOST = re.compile(r"^[A-Za-z0-9.\-]+(?::\d{1,5})?$")


def door_folder(state_directory: str | os.PathLike[str]) -> Path:
    return Path(state_directory) / "door"


#: The door's judged drop days, beside its other files (block 43, section 4).
JUDGED_DIRNAME = "judged"


def judged_folder(state_directory: str | os.PathLike[str]) -> Path:
    """Where the door keeps the drop days it judged, between its starts: in its own folder on this PC, never in
    the copy of his state it answers from."""
    return door_folder(state_directory) / JUDGED_DIRNAME


#: The door's copy of his state, beside its other files and kept between its starts (block 44, section 1(b); his
#: 272): out of the temporary folder, whose week-old files Windows' Storage Sense deletes.
COPY_DIRNAME = "copy"


def copy_folder(state_directory: str | os.PathLike[str]) -> Path:
    """Where the door keeps its copy of his state: ``state/door/copy`` on this PC (never copied into itself:
    ``world.SKIPPED_FOLDERS``), looked at against his files at every start."""
    return door_folder(state_directory) / COPY_DIRNAME


def _utcnow() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


def _now() -> float:
    return time.time()


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _slow_hash(secret: str, salt: bytes, rounds: int = HASH_ROUNDS) -> str:
    return hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, rounds).hex()


def _normal_code(code: str) -> str:
    """A setup code as typed: any case, any spacing or hyphens between the words."""
    return " ".join(re.split(r"[\s\-_,.]+", code.strip().lower())).strip()


# ------------------------------------------------------------- door.json --

def read_door(state_directory: str | os.PathLike[str]) -> dict[str, Any]:
    """What door.json says, or an empty dict when setup has never been run."""
    try:
        raw = json.loads((door_folder(state_directory) / "door.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_door(state_directory: str | os.PathLike[str], data: Mapping[str, Any]) -> Path:
    folder = door_folder(state_directory)
    folder.mkdir(parents=True, exist_ok=True)
    return write_json_atomically(folder / "door.json", dict(data))


def is_on(state_directory: str | os.PathLike[str]) -> bool:
    return bool(read_door(state_directory).get("on"))


def address_of(state_directory: str | os.PathLike[str]) -> str:
    """The public https address the owner pinned (``door address``), or "" when none is."""
    said = str(read_door(state_directory).get("address") or "").strip().rstrip("/")
    return said if said.startswith("https://") else ""


def pin_address(state_directory: str | os.PathLike[str], address: str) -> str:
    """Pin the tunnel's public address: an empty string when it is kept, or why not.

    Tailscale Funnel passes the public name on as the Host (and as
    X-Forwarded-Host), which is how the door names itself when nothing is
    pinned; pinned, the door names itself by this address whatever a request
    says, so a program on this PC cannot make it name another.
    """
    data = read_door(state_directory)
    if not data:
        return "The door has never been set up. Run 'python -m compass door setup' first."
    parsed = urllib.parse.urlsplit(str(address or "").strip())
    if parsed.scheme != "https" or not parsed.hostname or parsed.path not in ("", "/", "/mcp") \
            or parsed.query or parsed.fragment:
        return "Give the tunnel's address as https://<name>, for example https://dedicated-pc.tail1234.ts.net"
    data["address"] = f"https://{parsed.netloc.lower()}"
    _write_door(state_directory, data)
    return ""


def port_of(state_directory: str | os.PathLike[str]) -> int:
    try:
        return int(read_door(state_directory).get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        return DEFAULT_PORT


def setup(state_directory: str | os.PathLike[str], *, now: _dt.datetime | None = None) -> str:
    """Turn the door on and make a new setup code; the code itself is returned, only its hash is kept."""
    now = now or _utcnow()
    code = " ".join(secrets.choice(WORDS) for _ in range(SETUP_CODE_WORDS))
    salt = secrets.token_bytes(16)
    data = read_door(state_directory)
    data.update({
        "what": "The door from outside: on or off, the port it listens on (this computer only), and the "
                "one-time setup code's hash. Written by 'python -m compass door setup', 'door on' and 'door off'.",
        "on": True,
        "port": int(data.get("port") or DEFAULT_PORT),
        "set_up_at": now.isoformat(),
        "setup_code": {"salt": salt.hex(), "rounds": HASH_ROUNDS, "hash": _slow_hash(_normal_code(code), salt),
                       "expires_at": (now + _dt.timedelta(hours=SETUP_CODE_HOURS)).isoformat()},
    })
    _write_door(state_directory, data)
    return code


def switch(state_directory: str | os.PathLike[str], on: bool) -> bool:
    """Flip the door; False when setup has never been run."""
    data = read_door(state_directory)
    if not data:
        return False
    data["on"] = bool(on)
    data["switched_at"] = _utcnow().isoformat()
    _write_door(state_directory, data)
    return True


def setup_code_matches(state_directory: str | os.PathLike[str], code: str, *,
                       now: _dt.datetime | None = None) -> str:
    """An empty string when the code is the current one; otherwise why not."""
    stored = read_door(state_directory).get("setup_code") or {}
    if not stored.get("hash"):
        return "No setup code has been made. Run 'python -m compass door setup' on the PC first."
    try:
        expires = _dt.datetime.fromisoformat(str(stored.get("expires_at")))
    except ValueError:
        expires = None
    if expires is None or (now or _utcnow()) > expires:
        return "The setup code has expired. Run 'python -m compass door setup' again for a new one."
    found = _slow_hash(_normal_code(code), bytes.fromhex(stored["salt"]), int(stored.get("rounds") or HASH_ROUNDS))
    return "" if hmac.compare_digest(found, stored["hash"]) else "That is not the setup code."


# --------------------------------------------------------------- health --

def read_health(state_directory: str | os.PathLike[str]) -> dict[str, Any]:
    try:
        raw = json.loads((door_folder(state_directory) / "health.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


#: The door's hang watch (block 61, section 1; his 443): the file its watchdog keeps open while it beats, the name a
#: written one is kept under, and how many of those are kept.
HANG_ARMED = "hang-armed.txt"
HANG_PREFIX = "hang-"
HANGS_KEPT = 10


def keep_the_hang(state_directory: str | os.PathLike[str], *, patience: float = 0.0) -> Path | None:
    """A stack dump the watchdog wrote, kept under its own name - ``hang-<UTC time>.txt``, the time the dump was
    written - with at most HANGS_KEPT of them, the oldest dropped; None when the armed file is empty or absent.

    Called by the door at its start and when it beats again after a dump, and by the keeper once it has ended a door
    (a file the door holds open cannot be renamed on Windows, and an ended process lets go of it a moment later:
    ``patience`` seconds of tries)."""
    folder = door_folder(state_directory)
    armed = folder / HANG_ARMED
    try:
        stat = armed.stat()
    except OSError:
        return None
    if not stat.st_size:
        return None
    at = _dt.datetime.fromtimestamp(stat.st_mtime, tz=_dt.timezone.utc)
    kept, n = folder / f"{HANG_PREFIX}{at:%Y%m%dT%H%M%SZ}.txt", 1
    while kept.exists():
        n += 1
        kept = folder / f"{HANG_PREFIX}{at:%Y%m%dT%H%M%SZ}-{n}.txt"
    ends = time.monotonic() + patience
    while True:
        try:
            os.replace(armed, kept)
            break
        except OSError:
            if time.monotonic() >= ends:
                return None
            time.sleep(0.1)
    hangs = sorted(p for p in folder.glob(f"{HANG_PREFIX}*.txt") if p.name != HANG_ARMED)
    for old in hangs[:-HANGS_KEPT]:
        try:
            old.unlink()
        except OSError:
            pass
    return kept


class HangWatch:
    """The door's watchdog (block 61, section 1; his 443): armed again at every heartbeat; when the heartbeat has not
    moved for ``seconds`` it writes every thread's stack into ``state/door/hang-armed.txt`` - from the interpreter's
    own watchdog thread (``faulthandler``), which writes even while every Python thread is stuck - before the keeper
    ends the door.  The keeper keeps the file under its time once the door is ended; a door whose beat comes back
    after a dump keeps it itself at that beat."""

    def __init__(self, state_directory: str | os.PathLike[str], seconds: float) -> None:
        self.state_directory = state_directory
        self.seconds = float(seconds)
        self.file: Any = None
        #: Dumps this door wrote and lived on after, and one an earlier door left behind (kept at the first beat).
        self.kept: list[Path] = []
        self.left_over: Path | None = None
        self._armed_once = False

    def _written(self) -> bool:
        try:
            return os.fstat(self.file.fileno()).st_size > 0
        except (OSError, ValueError):
            return False

    def beat(self) -> None:
        """The heartbeat moved: the watch is armed again for ``seconds`` from now."""
        import faulthandler

        faulthandler.cancel_dump_traceback_later()
        if self.file is not None and self._written():
            self.file.close()
            self.file = None
        if self.file is None:
            found = keep_the_hang(self.state_directory)
            if found is not None and self._armed_once:
                self.kept.append(found)
            elif found is not None:
                self.left_over = found
            self._armed_once = True
            folder = door_folder(self.state_directory)
            folder.mkdir(parents=True, exist_ok=True)
            self.file = open(folder / HANG_ARMED, "w", encoding="utf-8")
        faulthandler.dump_traceback_later(self.seconds, repeat=False, file=self.file, exit=False)

    def close(self) -> None:
        """The door closes: the watch is cancelled, and the armed file taken away when nothing was written in it."""
        import faulthandler

        faulthandler.cancel_dump_traceback_later()
        if self.file is None:
            return
        written = self._written()
        self.file.close()
        self.file = None
        if not written:
            try:
                (door_folder(self.state_directory) / HANG_ARMED).unlink()
            except OSError:
                pass


def write_health(state_directory: str | os.PathLike[str], *, port: int, doing: str,
                 alive: bool = True, questions: "QuestionLog | None" = None) -> Path:
    folder = door_folder(state_directory)
    folder.mkdir(parents=True, exist_ok=True)
    last = questions.last() if questions is not None else None
    import platform

    from ..version import running_commit

    return write_json_atomically(folder / "health.json", {
        "what": "The door's heartbeat: alive, what it is doing, and the last question it answered.",
        "alive": bool(alive), "pid": os.getpid(), "machine": platform.node(), "port": int(port),
        # The commit it runs, read once at its start (block 51, section 3).
        "commit": running_commit(),
        "written_at": _utcnow().isoformat(), "doing": doing, "last_question": last})


# ---------------------------------------------------------------- login --

class Login:
    """The one user, his clients and his logins, kept in ``login.json``."""

    def __init__(self, folder: Path, *, clock: Callable[[], float] = _now) -> None:
        self.folder = Path(folder)
        self.path = self.folder / "login.json"
        self.clock = clock
        self.lock = threading.RLock()
        self._codes: dict[str, dict[str, Any]] = {}
        self._wrong: list[float] = []
        self._locked_until = 0.0
        self.data = self._read()

    def _read(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw.setdefault("clients", {})
                raw.setdefault("tokens", {})
                raw.setdefault("generation", 1)
                return raw
        except (OSError, ValueError):
            pass
        return {"what": "The door's login: the pass phrase's salted hash, the clients that registered, "
                        "and the logins, each kept only as a hash.",
                "pass_phrase": None, "generation": 1, "clients": {}, "tokens": {}}

    def _save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        write_json_atomically(self.path, self.data)

    # -- tries ---------------------------------------------------------------

    def _refused_while_locked(self) -> str:
        now = self.clock()
        if now < self._locked_until:
            minutes = max(1, round((self._locked_until - now) / 60))
            return f"Too many wrong tries. The login is locked for {counted(minutes, 'more minute')}."
        return ""

    def _a_wrong_try(self, said: str) -> str:
        now = self.clock()
        self._wrong = [t for t in self._wrong if now - t < WRONG_WINDOW_SECONDS] + [now]
        if len(self._wrong) >= WRONG_TRIES:
            self._locked_until = now + LOCK_SECONDS
            self._wrong = []
            return "Too many wrong tries. The login is locked for 10 minutes."
        return said

    def locked(self) -> bool:
        return self.clock() < self._locked_until

    # -- the pass phrase ----------------------------------------------------------

    @property
    def has_pass_phrase(self) -> bool:
        return bool(self.data.get("pass_phrase"))

    def set_first(self, phrase: str, setup_code: str) -> str:
        """Set the pass phrase the first time, with the setup code; empty, or why it was refused."""
        with self.lock:
            locked = self._refused_while_locked()
            if locked:
                return locked
            if self.has_pass_phrase:
                return "The pass phrase is already set. It can only be changed with the old one."
            wrong = setup_code_matches(self.folder.parent, setup_code)
            if wrong:
                return self._a_wrong_try(wrong)
            if len(phrase) < PASS_PHRASE_SHORTEST:
                return f"A pass phrase needs at least {PASS_PHRASE_SHORTEST} characters."
            self._store_phrase(phrase)
            return ""

    def change(self, old: str, new: str) -> str:
        with self.lock:
            refused = self.check(old)
            if refused:
                return refused
            if len(new) < PASS_PHRASE_SHORTEST:
                return f"A pass phrase needs at least {PASS_PHRASE_SHORTEST} characters."
            self._store_phrase(new)
            # Every login there has been was made with the old one.
            self.data["generation"] = int(self.data.get("generation") or 1) + 1
            self.data["tokens"] = {}
            self._save()
            return ""

    def _store_phrase(self, phrase: str) -> None:
        salt = secrets.token_bytes(16)
        self.data["pass_phrase"] = {"salt": salt.hex(), "rounds": HASH_ROUNDS, "hash": _slow_hash(phrase, salt),
                                    "set_at": _utcnow().isoformat()}
        self._save()

    def check(self, phrase: str) -> str:
        """An empty string when the pass phrase is right; otherwise why not."""
        with self.lock:
            locked = self._refused_while_locked()
            if locked:
                return locked
            stored = self.data.get("pass_phrase")
            if not stored:
                return "No pass phrase is set yet."
            found = _slow_hash(phrase, bytes.fromhex(stored["salt"]), int(stored.get("rounds") or HASH_ROUNDS))
            if hmac.compare_digest(found, stored["hash"]):
                return ""
            return self._a_wrong_try("That is not the pass phrase.")

    # -- clients ---------------------------------------------------------------------

    def register(self, metadata: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str]:
        uris = metadata.get("redirect_uris")
        if not isinstance(uris, list) or not uris or not all(isinstance(u, str) for u in uris):
            return None, "redirect_uris must be a list of addresses"
        for uri in uris:
            if not _redirect_allowed(uri):
                return None, f"a redirect address must use https, or http on this computer: {uri}"
        with self.lock:
            if len(self.data["clients"]) >= MOST_CLIENTS:
                return None, "too many clients are registered"
            client_id = "compass-" + secrets.token_urlsafe(16)
            record = {"client_id": client_id, "client_name": str(metadata.get("client_name") or "")[:100],
                      "redirect_uris": list(uris), "client_id_issued_at": int(self.clock()),
                      "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
                      "token_endpoint_auth_method": "none"}
            self.data["clients"][client_id] = record
            self._save()
        return dict(record), ""

    def client(self, client_id: str) -> dict[str, Any] | None:
        return self.data["clients"].get(client_id)

    # -- codes and tokens -------------------------------------------------------------

    def make_code(self, *, client_id: str, redirect_uri: str, challenge: str, resource: str, scope: str) -> str:
        code = secrets.token_urlsafe(32)
        with self.lock:
            now = self.clock()
            self._codes = {k: v for k, v in self._codes.items() if v["expires"] > now}
            self._codes[code] = {"client_id": client_id, "redirect_uri": redirect_uri, "challenge": challenge,
                                 "resource": resource, "scope": scope, "expires": now + CODE_SECONDS}
        return code

    def redeem_code(self, code: str, *, client_id: str, redirect_uri: str, verifier: str,
                    resource: str) -> tuple[dict[str, Any] | None, str]:
        with self.lock:
            record = self._codes.pop(code, None)          # a code works once
        if record is None or record["expires"] < self.clock():
            return None, "invalid_grant"
        if record["client_id"] != client_id or record["redirect_uri"] != redirect_uri:
            return None, "invalid_grant"
        expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii", "ignore")).digest()) \
            .decode("ascii").rstrip("=")
        if not verifier or not hmac.compare_digest(expected, record["challenge"]):
            return None, "invalid_grant"
        if resource and record["resource"] and resource.rstrip("/") != record["resource"].rstrip("/"):
            return None, "invalid_target"
        return self._issue(client_id, record["resource"], record["scope"]), ""

    def refresh(self, token: str, *, client_id: str) -> tuple[dict[str, Any] | None, str]:
        with self.lock:
            key = _hash_token(token)
            record = self.data["tokens"].get(key)
            if (record is None or record["kind"] != "refresh" or record["client_id"] != client_id
                    or record["expires"] < self.clock() or record["generation"] != self.data["generation"]):
                return None, "invalid_grant"
            # Renewal tokens work once: the old one goes as the new one comes.
            del self.data["tokens"][key]
            return self._issue(client_id, record["resource"], record["scope"]), ""

    def _issue(self, client_id: str, resource: str, scope: str) -> dict[str, Any]:
        access, renewal = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self.lock:
            now = self.clock()
            expires = now + LOGIN_DAYS * 86400
            base = {"client_id": client_id, "resource": resource, "scope": scope,
                    "generation": self.data["generation"], "issued": now}
            tokens = {k: v for k, v in self.data["tokens"].items() if v["expires"] > now}
            tokens[_hash_token(access)] = {**base, "kind": "access", "expires": expires}
            tokens[_hash_token(renewal)] = {**base, "kind": "refresh", "expires": expires}
            self.data["tokens"] = tokens
            self._save()
        return {"access_token": access, "token_type": "Bearer", "expires_in": LOGIN_DAYS * 86400,
                "refresh_token": renewal, "scope": scope}

    def access(self, token: str, resource: str) -> dict[str, Any] | None:
        """The login a bearer token belongs to, if it is a current one for this door."""
        with self.lock:
            record = self.data["tokens"].get(_hash_token(token))
            generation = self.data["generation"]
        if record is None or record["kind"] != "access" or record["expires"] < self.clock():
            return None
        if record["generation"] != generation:
            return None
        if record["resource"] and resource and record["resource"].rstrip("/") != resource.rstrip("/"):
            return None
        return record


def _redirect_allowed(uri: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(uri)
    except ValueError:
        return False
    if parsed.fragment:
        return False
    if parsed.scheme == "https" and parsed.hostname:
        return True
    return parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")


# ------------------------------------------------------------- questions --

#: The argument that carries his question; the log keeps it apart from what was looked for.
QUESTION_ARGUMENT = "question"

#: The most characters of his question, and of what was looked for, one log line keeps.
MOST_LOGGED = 500


class QuestionLog:
    """One text line per look-up (phone 1, section 4).  Never an answer, never the key, never a token.

    His words, 27 September: "yes write a log of all questions, shouldnt take much
    space since it should only be text right?"  Each line: when (UTC and his own
    clock), which look-up, what it looked for, where the answer came from - the
    game's servers, or Compass and how old its record was - how long it took, how
    many rows, which login, and his question in his own words when Claude passed it.
    """

    def __init__(self, folder: Path, *, secrets_of: Callable[[], Sequence[str]] | None = None) -> None:
        self.path = Path(folder) / "questions.jsonl"
        self.lock = threading.Lock()
        #: Strings no line may carry (the key, and either half of it): taken out if they appear.
        self.secrets_of = secrets_of or (lambda: ())

    def add(self, tool: str, client: Mapping[str, Any] | None, *, arguments: Mapping[str, Any] | None = None,
            answer: Mapping[str, Any] | None = None, seconds: float | None = None, failed: str = "") -> dict[str, Any]:
        now = _utcnow()
        arguments = dict(arguments or {})
        question = str(arguments.pop(QUESTION_ARGUMENT, "") or "")[:MOST_LOGGED]
        looked_for = {str(k): _short(v) for k, v in arguments.items()}
        line: dict[str, Any] = {
            "at": now.isoformat(), "local": now.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z").strip(),
            "tool": tool, "looked_for": looked_for, "question": question,
            "from": answered_from(answer),
            "seconds": None if seconds is None else round(float(seconds), 3),
            "rows": len((answer or {}).get("rows") or []) if answer is not None else None,
            "client": (client or {}).get("client_name") or "", "client_id": (client or {}).get("client_id") or ""}
        if failed:
            line["failed"] = failed[:MOST_LOGGED]
        text = json.dumps(line, ensure_ascii=False)
        for secret in self.secrets_of() or ():
            if secret and secret in text:
                text = text.replace(secret, "(the key is never logged)")
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(text + "\n")
        return line

    def last(self) -> dict[str, Any] | None:
        try:
            with self.path.open("rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - 4096))
                tail = handle.read().decode("utf-8", "replace").strip().splitlines()
        except OSError:
            return None
        for raw in reversed(tail):
            try:
                return json.loads(raw)
            except ValueError:
                continue
        return None


def _short(value: Any) -> Any:
    """What was looked for, kept short: a long value is cut, never logged whole."""
    if isinstance(value, str):
        return value[:MOST_LOGGED]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return json.dumps(value, ensure_ascii=False, default=str)[:MOST_LOGGED]


def answered_from(answer: Mapping[str, Any] | None) -> str:
    """Where an answer came from, in words, from the answer's own "read" - never its content."""
    if answer is None:
        return "no answer"
    read = answer.get("read") or {}
    stamps = read.get("from") if isinstance(read, Mapping) else None
    if isinstance(stamps, list) and stamps:
        live = [s for s in stamps if isinstance(s, Mapping) and s.get("from") == "servers"]
        kept = [s for s in stamps if isinstance(s, Mapping) and s.get("from") in ("record", "list")]
        if live and not kept:
            return "the game's servers"
        if kept:
            oldest = max(float(s.get("age_minutes") or 0) for s in kept)
            # Rounded DOWN, as every age's minutes are (block 36, section 4).
            from ..words import counted, whole_minutes

            said = f"Compass's record, {counted(whole_minutes(oldest), 'minute')} old"
            return f"the game's servers and {said}" if live else said
        return "neither the game's servers nor Compass's records"
    if isinstance(read, Mapping) and read:
        ages = ", ".join(v if v.lower().startswith(str(k).lower()) else f"{k} {v}"
                         for k, v in read.items() if isinstance(v, str) and v)[:200]
        return f"Compass ({ages})" if ages else "Compass"
    return "Compass"


# ----------------------------------------------------------------- pages --

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Compass door</title>
<style>body{{font:16px system-ui,sans-serif;background:#10141a;color:#e8e6e3;margin:0;padding:24px}}
main{{max-width:420px;margin:0 auto}}h1{{font-size:20px}}p{{color:#b8b4ad;line-height:1.4}}
input{{width:100%;box-sizing:border-box;font-size:16px;padding:10px;margin:6px 0 14px;border-radius:6px;
border:1px solid #444;background:#1b2129;color:#e8e6e3}}button{{font-size:16px;padding:10px 18px;border-radius:6px;
border:0;background:#c9a24a;color:#10141a}}.bad{{color:#e77}}.who{{color:#e8e6e3}}</style></head>
<body><main><h1>{title}</h1>{body}</main></body></html>"""


def _page(title: str, body: str) -> bytes:
    return PAGE.format(title=html.escape(title), body=body).encode("utf-8")


def _hidden(params: Mapping[str, str]) -> str:
    return "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">'
                   for k, v in params.items())


def _change_form(problem: str) -> str:
    said = f'<p class="bad">{html.escape(problem)}</p>' if problem else ""
    return (f"{said}<p>Changing the pass phrase ends every login there has been.</p>"
            f"<form method=post action=/pass-phrase>"
            f"<label>Old pass phrase<input type=password name=old required autocomplete=current-password></label>"
            f"<label>New pass phrase<input type=password name=new minlength={PASS_PHRASE_SHORTEST} required "
            f"autocomplete=new-password></label>"
            f"<label>Again<input type=password name=again required autocomplete=new-password></label>"
            f"<button>Change it</button></form>")


# ------------------------------------------------------------------ door --

@dataclass
class Door:
    """Everything a request needs: the protocol, the login and the question log."""

    protocol: Protocol
    login: Login
    log: QuestionLog
    port: int = DEFAULT_PORT
    logger: Any = None
    sessions: dict[str, Session] = field(default_factory=dict)
    #: The public address the owner pinned, or "" (``door address``).
    address: str = ""

    #: The most handshake sessions kept; the oldest go first.
    MOST_SESSIONS = 200

    def base_for(self, headers: Any) -> str:
        """The address the client used to reach the door.

        On this computer that is http://127.0.0.1:8800; through a tunnel it is
        the tunnel's public address, which the tunnel passes on as the Host.  A
        Host that is not a plain name and port is not believed.

        Tailscale Funnel (its serve.go, read 27 September 2026) keeps the public
        name as the Host, sets X-Forwarded-Host to it and X-Forwarded-Proto to
        https, and marks the request Tailscale-Funnel-Request: ?1.  When the owner
        has pinned the address (``door address``), a request that did not come to
        127.0.0.1 is answered with that address whatever it says.
        """
        host = str(headers.get("X-Forwarded-Host") or headers.get("Host") or "").strip()
        if not host or not _HOST.match(host):
            return f"http://127.0.0.1:{self.port}"
        name = host.split(":")[0].lower()
        local = name in ("127.0.0.1", "localhost")
        if not local and self.address:
            return self.address
        proto = str(headers.get("X-Forwarded-Proto") or ("http" if local else "https")).lower()
        proto = proto if proto in ("http", "https") else "https"
        return f"{proto}://{host}"

    @staticmethod
    def resource_metadata(base: str) -> dict[str, Any]:
        return {"resource": base + "/mcp", "authorization_servers": [base], "scopes_supported": [SCOPE],
                "bearer_methods_supported": ["header"], "resource_name": "GW2 Compass"}

    @staticmethod
    def server_metadata(base: str) -> dict[str, Any]:
        return {"issuer": base, "authorization_endpoint": base + "/authorize", "token_endpoint": base + "/token",
                "registration_endpoint": base + "/register", "response_types_supported": ["code"],
                "response_modes_supported": ["query"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none"],
                "scopes_supported": [SCOPE], "authorization_response_iss_parameter_supported": True}

    @staticmethod
    def challenge(base: str, problem: str = "") -> str:
        said = f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource/mcp", scope="{SCOPE}"'
        if problem:
            said += f', error="invalid_token", error_description="{problem}"'
        return said


def make_handler(door: Door) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "Compass"
        sys_version = ""

        def log_message(self, format: str, *args: Any) -> None:     # noqa: A002 - the base class's name
            if door.logger is not None:
                door.logger.debug("door %s", format % args)

        @property
        def base(self) -> str:
            return door.base_for(self.headers)

        # -- writing ----------------------------------------------------------------

        def _send(self, status: int, body: bytes = b"", content_type: str = "application/json",
                  headers: Mapping[str, str] | None = None) -> None:
            self.send_response(status)
            if body:
                self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _json(self, status: int, payload: Any, headers: Mapping[str, str] | None = None) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers)

        def _html(self, status: int, body: bytes) -> None:
            self._send(status, body, "text/html; charset=utf-8",
                       {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'",
                        "Referrer-Policy": "no-referrer"})

        def _body(self) -> bytes | None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return None
            if length < 0 or length > MOST_BODY:
                return None
            return self.rfile.read(length) if length else b""

        def _form(self) -> dict[str, str]:
            raw = self._body() or b""
            return {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode("utf-8", "replace")).items()}

        # -- routes -------------------------------------------------------------------

        def do_GET(self) -> None:  # noqa: N802
            path, _, query = self.path.partition("?")
            if path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"):
                self._json(200, door.resource_metadata(self.base))
            elif path in ("/.well-known/oauth-authorization-server", "/.well-known/openid-configuration"):
                self._json(200, door.server_metadata(self.base))
            elif path == "/authorize":
                self._authorize_page({k: v[0] for k, v in urllib.parse.parse_qs(query).items()})
            elif path == "/pass-phrase":
                self._html(200, _page("Change the pass phrase", _change_form("")))
            elif path == "/mcp":
                self._send(405, headers={"Allow": "POST"})
            elif path == "/":
                self._html(200, _page("Compass", "<p>This is the door to Compass. Add it as a connector on "
                                                 "the claude.ai site; it asks you to log in there.</p>"))
            else:
                self._json(404, {"error": "not found"})

        def do_DELETE(self) -> None:  # noqa: N802
            self._send(405, headers={"Allow": "POST"})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.partition("?")[0]
            if path == "/register":
                self._register()
            elif path == "/authorize":
                self._authorize_post()
            elif path == "/token":
                self._token()
            elif path == "/mcp":
                self._mcp()
            elif path == "/pass-phrase":
                self._change()
            else:
                self._json(404, {"error": "not found"})

        # -- the login --------------------------------------------------------------------

        def _register(self) -> None:
            raw = self._body()
            try:
                metadata = json.loads(raw or b"{}")
            except ValueError:
                metadata = None
            if not isinstance(metadata, dict):
                self._json(400, {"error": "invalid_client_metadata", "error_description": "not a JSON object"})
                return
            record, problem = door.login.register(metadata)
            if record is None:
                self._json(400, {"error": "invalid_redirect_uri", "error_description": problem})
                return
            if metadata.get("application_type") in ("web", "native"):
                record = {**record, "application_type": metadata["application_type"]}
            self._json(201, record)

        def _authorization_problem(self, params: Mapping[str, str]) -> tuple[str, bool]:
            """Why an authorization request cannot go on, and whether the client may be told by redirect."""
            client = door.login.client(params.get("client_id", ""))
            if client is None:
                return "This client is not registered with Compass.", False
            if params.get("redirect_uri", "") not in client["redirect_uris"]:
                return "This return address is not one the client registered.", False
            if params.get("response_type") != "code":
                return "unsupported_response_type", True
            if params.get("code_challenge_method") != "S256" or not params.get("code_challenge"):
                return "invalid_request", True
            resource = params.get("resource", "").rstrip("/")
            if resource and resource not in (self.base + "/mcp", self.base):
                return "invalid_target", True
            return "", True

        def _authorize_page(self, params: Mapping[str, str], problem: str = "", status: int = 200) -> None:
            wrong, redirectable = self._authorization_problem(params)
            if wrong and not redirectable:
                self._html(400, _page("Compass door", f'<p class="bad">{html.escape(wrong)}</p>'))
                return
            if wrong:
                self._back_to_client(params, error_code=wrong)
                return
            keep = {k: params.get(k, "") for k in ("response_type", "client_id", "redirect_uri", "state",
                                                    "code_challenge", "code_challenge_method", "resource", "scope")}
            client = door.login.client(params["client_id"]) or {}
            host = urllib.parse.urlsplit(params["redirect_uri"]).hostname or "?"
            who = (f'<p>Asking: <span class="who">{html.escape(client.get("client_name") or "an unnamed client")}'
                   f'</span>, returning to <span class="who">{html.escape(host)}</span>.</p>')
            said = f'<p class="bad">{html.escape(problem)}</p>' if problem else ""
            if not door.login.has_pass_phrase:
                body = (f"{said}<p>No pass phrase is set yet. Type the setup code that "
                        f"<b>python -m compass door setup</b> printed on the PC, then choose a pass phrase. "
                        f"It can be set only this once; it can be changed later with the old one.</p>{who}"
                        f"<form method=post action=/authorize>{_hidden(keep)}"
                        f"<input type=hidden name=action value=set>"
                        f"<label>Setup code<input name=setup_code required autocomplete=off autocapitalize=none></label>"
                        f"<label>New pass phrase<input type=password name=pass_phrase minlength={PASS_PHRASE_SHORTEST} "
                        f"required autocomplete=new-password></label>"
                        f"<label>Again<input type=password name=again required autocomplete=new-password></label>"
                        f"<button>Set it and log in</button></form>")
                self._html(status, _page("Set the Compass pass phrase", body))
                return
            body = (f"{said}{who}<p>Log in to let it ask Compass questions. Every question only reads.</p>"
                    f"<form method=post action=/authorize>{_hidden(keep)}<input type=hidden name=action value=login>"
                    f"<label>Pass phrase<input type=password name=pass_phrase required "
                    f"autocomplete=current-password></label><button>Log in</button></form>")
            self._html(status, _page("Log in to Compass", body))

        def _authorize_post(self) -> None:
            form = self._form()
            wrong, redirectable = self._authorization_problem(form)
            if wrong:
                if redirectable:
                    self._back_to_client(form, error_code=wrong)
                else:
                    self._html(400, _page("Compass door", f'<p class="bad">{html.escape(wrong)}</p>'))
                return
            phrase = form.get("pass_phrase", "")
            if form.get("action") == "set":
                if door.login.has_pass_phrase:
                    self._html(409, _page("Compass door", '<p class="bad">The pass phrase is already set. '
                                                          'It can only be changed with the old one.</p>'))
                    return
                if phrase != form.get("again", ""):
                    self._authorize_page(form, "The two pass phrases are not the same.", 400)
                    return
                refused = door.login.set_first(phrase, form.get("setup_code", ""))
            else:
                refused = door.login.check(phrase)
            if refused:
                self._authorize_page(form, refused, 423 if door.login.locked() else 401)
                return
            code = door.login.make_code(client_id=form["client_id"], redirect_uri=form["redirect_uri"],
                                        challenge=form["code_challenge"],
                                        resource=(form.get("resource") or self.base + "/mcp").rstrip("/"),
                                        scope=form.get("scope") or SCOPE)
            self._back_to_client(form, code=code)

        def _back_to_client(self, params: Mapping[str, str], *, code: str = "", error_code: str = "") -> None:
            answer = {"iss": self.base}
            if code:
                answer["code"] = code
            if error_code:
                answer["error"] = error_code
            if params.get("state"):
                answer["state"] = params["state"]
            target = params["redirect_uri"]
            joiner = "&" if urllib.parse.urlsplit(target).query else "?"
            self._send(302, headers={"Location": target + joiner + urllib.parse.urlencode(answer)})

        def _token(self) -> None:
            form = self._form()
            grant = form.get("grant_type")
            client_id = form.get("client_id", "")
            if door.login.client(client_id) is None:
                self._json(401, {"error": "invalid_client"})
                return
            if grant == "authorization_code":
                issued, problem = door.login.redeem_code(form.get("code", ""), client_id=client_id,
                                                         redirect_uri=form.get("redirect_uri", ""),
                                                         verifier=form.get("code_verifier", ""),
                                                         resource=form.get("resource", ""))
            elif grant == "refresh_token":
                issued, problem = door.login.refresh(form.get("refresh_token", ""), client_id=client_id)
            else:
                issued, problem = None, "unsupported_grant_type"
            if issued is None:
                self._json(400, {"error": problem})
                return
            self._json(200, issued)

        def _change(self) -> None:
            form = self._form()
            if form.get("new", "") != form.get("again", ""):
                self._html(400, _page("Change the pass phrase",
                                      _change_form("The two new pass phrases are not the same.")))
                return
            refused = door.login.change(form.get("old", ""), form.get("new", ""))
            if refused:
                self._html(400, _page("Change the pass phrase", _change_form(refused)))
                return
            self._html(200, _page("Pass phrase changed", "<p>The pass phrase is changed, and every login "
                                                          "there was has ended. Log in again from each chat.</p>"))

        # -- the questions ----------------------------------------------------------------

        def _mcp(self) -> None:
            base = self.base
            origin = self.headers.get("Origin")
            if origin and origin.rstrip("/") not in (*ALLOWED_ORIGINS, base):
                self._json(403, error(None, -32600, "requests from this web page are not accepted"))
                return
            said = self.headers.get("Authorization") or ""
            token = said[7:].strip() if said[:7].lower() == "bearer " else ""
            if not token:
                self._json(401, error(None, -32600, "Unauthorized: this server needs a login; the "
                                                    "WWW-Authenticate header says where"),
                           headers={"WWW-Authenticate": door.challenge(base)})
                return
            login = door.login.access(token, base + "/mcp")
            if login is None:
                self._json(401, error(None, -32600, "Unauthorized: the token is not valid or has expired"),
                           headers={"WWW-Authenticate": door.challenge(base, "the token is not valid or has expired")})
                return
            raw = self._body()
            if raw is None:
                self._json(413, error(None, -32600, "the request is too large"))
                return
            try:
                message = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                self._json(400, error(None, -32700, f"not JSON: {exc}"))
                return
            if not isinstance(message, dict):
                self._json(400, error(None, -32600, "one JSON-RPC message per request"))
                return
            modern = is_modern(message)
            if modern:
                mismatch = self._header_mismatch(message)
                if mismatch:
                    self._json(400, error(message.get("id"), HEADER_MISMATCH, mismatch))
                    return
            headers: dict[str, str] = {}
            session = Session()
            if not modern:
                if message.get("method") == "initialize":
                    session_id = uuid.uuid4().hex
                    door.sessions[session_id] = session
                    while len(door.sessions) > door.MOST_SESSIONS:
                        door.sessions.pop(next(iter(door.sessions)))
                    headers["Mcp-Session-Id"] = session_id
                else:
                    session = door.sessions.get(self.headers.get("Mcp-Session-Id") or "", session)
            started = time.perf_counter()
            answer = door.protocol.handle(message, session)
            if message.get("method") == "tools/call":
                params = message.get("params") or {}
                result = (answer or {}).get("result") or {}
                said = result.get("structuredContent") if isinstance(result, Mapping) else None
                failed = ""
                if answer is not None and "error" in answer:
                    failed = str((answer.get("error") or {}).get("message") or "refused")
                elif isinstance(result, Mapping) and result.get("isError"):
                    failed = "the look-up could not answer"
                try:
                    door.log.add(str(params.get("name") if isinstance(params, dict) else ""),
                                 door.login.client(login["client_id"]),
                                 arguments=(params.get("arguments") if isinstance(params, dict)
                                            and isinstance(params.get("arguments"), dict) else {}),
                                 answer=said if isinstance(said, Mapping) else None,
                                 seconds=time.perf_counter() - started, failed=failed)
                except OSError:
                    pass
            if answer is None:
                self._send(202, headers=headers)
                return
            status = 200
            if modern and "error" in answer:
                # The current revision puts a protocol refusal in the HTTP status too.
                code = answer["error"].get("code")
                if code == METHOD_NOT_FOUND:
                    status = 404
                elif code in (UNSUPPORTED_VERSION, INVALID_PARAMS, HEADER_MISMATCH, MISSING_CAPABILITY):
                    status = 400
            self._json(status, answer, headers=headers)

        def _header_mismatch(self, message: Mapping[str, Any]) -> str:
            params = message.get("params") or {}
            meta = params.get("_meta") or {}
            version = self.headers.get("MCP-Protocol-Version")
            if version is None:
                return "Header mismatch: the MCP-Protocol-Version header is missing"
            if version != meta.get(META_VERSION):
                return (f"Header mismatch: MCP-Protocol-Version header value '{version}' does not match "
                        f"body value '{meta.get(META_VERSION)}'")
            method = self.headers.get("Mcp-Method")
            if method is None:
                return "Header mismatch: the Mcp-Method header is missing"
            if method != message.get("method"):
                return (f"Header mismatch: Mcp-Method header value '{method}' does not match body value "
                        f"'{message.get('method')}'")
            if message.get("method") == "tools/call":
                name = self.headers.get("Mcp-Name")
                if name is None:
                    return "Header mismatch: the Mcp-Name header is missing"
                if name.startswith("=?base64?") and name.endswith("?="):
                    try:
                        name = base64.b64decode(name[len("=?base64?"):-2]).decode("utf-8")
                    except (ValueError, UnicodeDecodeError):
                        return "Header mismatch: the Mcp-Name header is not valid base64"
                if name != params.get("name"):
                    return (f"Header mismatch: Mcp-Name header value '{name}' does not match body value "
                            f"'{params.get('name')}'")
            return ""

    return Handler


class DoorServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def open_door(protocol: Protocol, state_directory: str | os.PathLike[str], *, port: int | None = None,
              logger: Any = None, clock: Callable[[], float] = _now,
              secrets_of: Callable[[], Sequence[str]] | None = None) -> tuple[DoorServer, Door]:
    """Listen on 127.0.0.1 only.  Binding the port is also what keeps it to one door at a time."""
    folder = door_folder(state_directory)
    port = int(port if port is not None else port_of(state_directory))
    door = Door(protocol=protocol, login=Login(folder, clock=clock),
                log=QuestionLog(folder, secrets_of=secrets_of), port=port, logger=logger,
                address=address_of(state_directory))
    server = DoorServer(("127.0.0.1", port), make_handler(door))
    door.port = int(server.server_address[1])
    return server, door


__all__ = ["Door", "Login", "QuestionLog", "open_door", "make_handler", "door_folder", "judged_folder",
           "JUDGED_DIRNAME", "copy_folder", "COPY_DIRNAME", "read_door", "setup",
           "switch", "is_on", "port_of", "address_of", "pin_address", "answered_from", "setup_code_matches",
           "read_health", "write_health", "SCOPE", "HangWatch", "keep_the_hang", "HANG_ARMED", "HANG_PREFIX", "HANGS_KEPT",
           "LOGIN_DAYS", "WRONG_TRIES", "LOCK_SECONDS", "SETUP_CODE_WORDS", "DEFAULT_PORT", "ALLOWED_ORIGINS",
           "WORDS"]
