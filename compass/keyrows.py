"""Your API key and your DRF token: two rows on the Settings screen (block 18, section 5).

His words of 24 September: "Add the box in the window settings, dont need a
picture just make it following the layout" and "Two rows one for each token is
fine".  Until this block nothing in Compass wrote config.local.json: the key was
typed into the file by hand, and a PC that only views had no key at all.  Now
the window on the PC he plays on holds the key, reads the account itself, and
hears his drops on the token.

This module is the product's first writer of config.local.json.  It writes
only the file the window's own settings were read from (``settings.config_path``),
one value at a time: the JSON is read, the one key set, and the file written
back whole with the same indentation, so every other line stays as it was; the
file before the change is kept beside it as ``config.local.json.before-<when>``
(the two newest kept).  A file that does not parse is refused and left alone.
Neither value is ever logged, returned or shown: the key's state line names its
last four characters and nothing of the token.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

#: The words, letter for letter (block 18, section 5 (a)).
TITLE = "Your API key and your DRF token"
#: Since block 54 (question 399) the subline names every read of the window's own: the Refresh press and the
#: ten-minute reads of a PC on its own came in block 53 (sections 2 and 4).
SUBLINE = ("with the key this window reads your account itself: when you press Refresh on the Projects screen; "
           "right after a drop, so a drop is confirmed within a minute; every five minutes while the game runs "
           "here; and every ten minutes while the newest read from DEDICATED-PC is older than that or the NAS "
           "cannot be reached · the recorder on DEDICATED-PC stays the only one that writes the archive · the "
           "token lets this PC hear your drops the moment they land · both are kept in this PC's "
           "config.local.json and nowhere else")
KEY_LABEL = "API key"
TOKEN_LABEL = "DRF token"
KEY_PLACEHOLDER = "paste your key here"
TOKEN_PLACEHOLDER = "paste your token here"
SAVE = "save"
KEY_SET = "set, ends in …{last_four} · read by this window at once"
#: ...and on a PC that runs the recorder, what follows "at once".
KEY_SET_RECORDER = ", and by the recorder on this PC at its next start"
KEY_NOT_SET = "not set · this window sees your account only through DEDICATED-PC, every 10 minutes"
TOKEN_LISTENING = "set · listening"
TOKEN_NOT_LISTENING = "set · not listening: {reason}"
TOKEN_NOT_SET = "not set · not listening for drops on this PC"
#: A key the API refuses: nothing is written.
API_SAYS = "the API says: {words}"
#: ...and when the API could not be asked at all.
API_NOT_ASKED = "the API could not be asked: {reason}"
CANNOT_READ = "config.local.json could not be read: {reason}"
#: What the window says when it has no settings file of its own to keep a value in.
NO_FILE = "this window read no config.local.json, so there is nowhere to keep it"
#: A drf part that says nothing: the recorder's own words from its health card.
NOTHING_SAID = "the recorder's health file says nothing about DRF yet"

#: Where each value lives in the settings file.
WHERE = {"key": ("api_key",), "token": ("drf", "token")}
#: The copy kept beside the file before each change, and how many are kept.
BEFORE = ".before-"
BEFORE_KEPT = 2
#: Files this writer never writes, whatever the settings say: the templates.
NEVER_WRITTEN = ("config.viewer.json", "config.example.json")
#: The budget of a window that reads the account itself: this PC shares the
#: home network's one address with the recorder's 300 (section 5 (c)).
BURST, PER_SECOND = 20, 1.0


class Refused(ValueError):
    """A value that was not written, and why - in the words the row shows."""


# ------------------------------------------------------------------ the rows --

def key_state(key: str | None, *, runs_recorder: bool) -> str:
    key = (key or "").strip()
    if not key:
        return KEY_NOT_SET
    said = KEY_SET.format(last_four=key[-4:])
    return said + (KEY_SET_RECORDER if runs_recorder else "")


def token_state(token: str | None, drf: Mapping[str, Any] | None) -> str:
    if not (token or "").strip():
        return TOKEN_NOT_SET
    from .drf import LISTENING

    said = dict(drf or {})
    if said.get("state") == LISTENING:
        return TOKEN_LISTENING
    reason = str(said.get("reason") or said.get("state") or NOTHING_SAID)
    return TOKEN_NOT_LISTENING.format(reason=reason)


def panel(*, key: str | None, token: str | None, runs_recorder: bool,
          drf: Mapping[str, Any] | None) -> dict[str, Any]:
    """The panel as the screen shows it.  The values themselves never leave here."""
    return {"title": TITLE, "subline": SUBLINE, "save": SAVE,
            "rows": [{"which": "key", "label": KEY_LABEL, "placeholder": KEY_PLACEHOLDER,
                      "state": key_state(key, runs_recorder=runs_recorder)},
                     {"which": "token", "label": TOKEN_LABEL, "placeholder": TOKEN_PLACEHOLDER,
                      "state": token_state(token, drf)}]}


# ---------------------------------------------------------- the key's check --

def small_client(settings: Any, key: str | None, *, transport: Any = None) -> Any:
    """The product's own client on this key, with the window's small budget."""
    import dataclasses

    from gw2api.client import GW2Client

    config = settings.client
    # The recorder's reserves (30 for the account, 60 for the market...) are for a
    # bucket of 300; in one of 20 every request is this window's own, so none.
    config = dataclasses.replace(config, rate_limit=dataclasses.replace(
        config.rate_limit, capacity=BURST, refill_per_second=PER_SECOND,
        reserves={name: 0 for name in config.rate_limit.reserves}))
    return GW2Client(api_key=key, config=config, transport=transport)


#: How the product's own client words what the API answered (gw2api/retry.py):
#: the API's own text is the part in brackets, or after "forbidden: ".
_THE_APIS_TEXT = (re.compile(r"reported the key invalid \((?P<text>.*)\); this is documented"),
                  re.compile(r"forbidden: (?P<text>.*?)(?: \(gave up after \d+ attempts\))?$"))


def _api_words(exc: BaseException) -> str:
    """What the API itself said, as near as the client kept it."""
    body = getattr(exc, "body", None)
    if isinstance(body, Mapping) and body.get("text"):
        return str(body["text"])
    if isinstance(body, (bytes, str)) and str(body).strip():
        try:
            parsed = json.loads(body)
            if isinstance(parsed, Mapping) and parsed.get("text"):
                return str(parsed["text"])
        except (TypeError, ValueError):
            pass
    said = str(exc.args[0]) if exc.args else exc.__class__.__name__
    for pattern in _THE_APIS_TEXT:
        found = pattern.search(said)
        if found and found.group("text") and found.group("text") != "no detail":
            return found.group("text")
    said = re.sub(r"^/v2/[^:]*: ", "", said)
    return re.sub(r" \(gave up after \d+ attempts\)$", "", said)


def check_key(settings: Any, key: str, *, transport: Any = None) -> str:
    """"" for a key the API takes with the permissions reading the account needs,
    or the row's words for one it refuses.  Asked BEFORE anything is written:
    /v2/tokeninfo and the holdings permissions, with the product's own client."""
    from gw2api.errors import APIError, GW2Error, MissingPermissionError

    from .holdings import HOLDINGS_FEATURES

    client = small_client(settings, key, transport=transport)
    try:
        client.validate_permissions(HOLDINGS_FEATURES)
    except MissingPermissionError as exc:
        info = getattr(client, "_token_info", None)
        carried = ", ".join(getattr(info, "permissions", ()) or ()) or "no permissions"
        return API_SAYS.format(words=f"this key carries {carried}, without {', '.join(exc.missing)}")
    except APIError as exc:
        return API_SAYS.format(words=_api_words(exc))
    except GW2Error as exc:
        cause = getattr(exc, "cause", None)
        return API_NOT_ASKED.format(reason=str(cause or exc))
    return ""


# ---------------------------------------------------------------- the writer --

def _inside(path: Path, folder: str) -> bool:
    inner = os.path.normcase(os.path.abspath(path))
    outer = os.path.normcase(os.path.abspath(folder)).rstrip("\\/")
    return inner == outer or inner.startswith(outer + os.sep)


def _style(text: str) -> dict[str, Any]:
    """How the file was written, so it is written back the same way."""
    newline = "\r\n" if "\r\n" in text else "\n"
    indent: Any = None
    for line in text.splitlines()[1:]:
        stripped = line.lstrip(" \t")
        if stripped and len(stripped) != len(line):
            indent = line[: len(line) - len(stripped)]
            break
    return {"newline": newline, "indent": indent, "ascii": text.isascii(),
            "ends": text.endswith(("\n", "\r\n"))}


def _dump(data: Any, style: Mapping[str, Any]) -> str:
    text = json.dumps(data, indent=style["indent"], ensure_ascii=style["ascii"])
    if style["newline"] != "\n":
        text = text.replace("\n", style["newline"])
    return text + (style["newline"] if style["ends"] else "")


def own_copies(path: Path) -> list[Path]:
    """The safety copies this writer made of the file, oldest first by their stamp.

    Only ``<name>.before-<8 digits>-<6 digits>``, exactly: a copy he or another
    tool made by hand (``config.local.json.before-minis``) is never counted and
    never removed.  Until block 19 every ``.before-*`` was sorted by name, so a
    letter-named copy sorted after the stamped ones and the fresh stamped copy
    was the one removed (found at the install, 24 September)."""
    stamped = re.compile(re.escape(path.name + BEFORE) + r"(\d{8}-\d{6})")
    found = []
    try:
        names = list(path.parent.iterdir())
    except OSError:
        return []
    for candidate in names:
        match = stamped.fullmatch(candidate.name)
        if match and candidate.is_file():
            found.append((match.group(1), candidate))
    return [copy for _, copy in sorted(found)]


def write_value(config_path: str | os.PathLike[str] | None, which: str, value: str | None, *,
                now: _dt.datetime | None = None) -> Path:
    """Set (or, for an empty value, clear) one value in the settings file the
    window read, atomically, every other line kept; the file before the change
    is kept beside it.  Raises :class:`Refused` with the row's words."""
    from gw2api.settings import PATHS_ONLY_UNDER_ENV
    from gw2api.storage import replace_patiently

    if which not in WHERE:
        raise Refused(f"nothing called {which} is kept here")
    if not config_path:
        raise Refused(NO_FILE)
    path = Path(config_path)
    if path.name.lower() in NEVER_WRITTEN:
        raise Refused(f"{path.name} is a template and is never written")
    guard = os.environ.get(PATHS_ONLY_UNDER_ENV)
    if guard and not _inside(path, guard):
        raise Refused(f"a settings file outside {guard} is never written here: {path}")
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
        data = json.loads(text)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise Refused(CANNOT_READ.format(reason=exc)) from exc
    if not isinstance(data, dict):
        raise Refused(CANNOT_READ.format(reason="it does not hold a settings object"))
    node: Any = data
    keys = WHERE[which]
    for part in keys[:-1]:
        if node.get(part) is None:
            node[part] = {}
        node = node[part]
        if not isinstance(node, dict):
            raise Refused(CANNOT_READ.format(reason=f'"{part}" is not a group of settings'))
    clean = (value or "").strip()
    node[keys[-1]] = clean or None
    style = _style(text)
    body = _dump(data, style)
    if raw.startswith(b"\xef\xbb\xbf"):
        encoded = b"\xef\xbb\xbf" + body.encode("utf-8")
    else:
        encoded = body.encode("utf-8")
    when = (now or _dt.datetime.now()).strftime("%Y%m%d-%H%M%S")
    before = path.with_name(f"{path.name}{BEFORE}{when}")
    before.write_bytes(raw)
    for old in own_copies(path)[:-BEFORE_KEPT]:
        try:
            old.unlink()
        except OSError:
            pass
    writing = path.with_name(path.name + ".writing")
    with open(writing, "wb") as out:
        out.write(encoded)
        out.flush()
        os.fsync(out.fileno())
    replace_patiently(writing, path)
    return path


def read_value(config_path: str | os.PathLike[str] | None, which: str) -> str | None:
    """The value as the file holds it now, read afresh (never logged)."""
    if not config_path or which not in WHERE:
        return None
    try:
        node: Any = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    for part in WHERE[which]:
        node = node.get(part) if isinstance(node, Mapping) else None
    return node.strip() if isinstance(node, str) and node.strip() else None


__all__ = ["TITLE", "SUBLINE", "KEY_LABEL", "TOKEN_LABEL", "KEY_PLACEHOLDER", "TOKEN_PLACEHOLDER", "SAVE",
           "KEY_SET", "KEY_SET_RECORDER", "KEY_NOT_SET", "TOKEN_LISTENING", "TOKEN_NOT_LISTENING",
           "TOKEN_NOT_SET", "API_SAYS", "API_NOT_ASKED", "CANNOT_READ", "Refused", "key_state", "token_state",
           "panel", "check_key", "small_client", "write_value", "read_value", "own_copies", "BURST", "PER_SECOND"]
