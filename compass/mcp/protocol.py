"""The Model Context Protocol, the part of it Compass speaks: tools, and nothing else.

A client asks what tools there are and calls one; everything else the protocol
offers - resources, prompts, sampling, subscriptions - is declined, because a
server that answers questions about his account has no business offering more.

Two eras of the protocol are in use and both are answered:

* **2026-07-28**, the current revision.  No handshake: every request carries
  its protocol version and the client's capabilities in ``_meta``, every result
  carries ``resultType``, and ``server/discover`` says what this server is.
* **2025-11-25 and earlier**, which open with ``initialize`` and
  ``notifications/initialized``.  The Claude app and the claude.ai connector
  may still open that way, so a request with no ``_meta`` version is served
  under the version the ``initialize`` settled on.

This module knows nothing about transports: it takes one decoded JSON-RPC
message and returns the decoded answer, or None for a notification.  The pipe
(``stdio``) and the door (``door``) carry the bytes.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

#: The current revision, answered statelessly.
MODERN = "2026-07-28"

#: The handshake revisions, newest first.  A client asking ``initialize`` for
#: one of these gets it; a client asking for anything else gets the newest.
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

SERVER_NAME = "compass"
SERVER_TITLE = "GW2 Compass"
SERVER_VERSION = "11"

INSTRUCTIONS = (
    "GW2 Compass knows the owner's Guild Wars 2 account: his projects and their plans, "
    "what to do next today, what he holds and where, his position in the game, the market "
    "and the health of the programs that record it. Every answer has 'spoken', plain words "
    "to say aloud, and 'rows', the lines behind them. Read the spoken part to him first. "
    "Every tool only reads; nothing here changes his account, his projects or his files.")

# JSON-RPC's own codes, and the protocol's.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
UNSUPPORTED_VERSION = -32022

META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"


def server_info() -> dict[str, str]:
    return {"name": SERVER_NAME, "title": SERVER_TITLE, "version": SERVER_VERSION}


@dataclass
class Tool:
    """One question Compass answers."""

    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    #: Takes the call's arguments, returns the structured answer
    #: (``{"spoken": ..., "rows": [...], ...}``).
    handler: Callable[[Mapping[str, Any]], dict[str, Any]]

    def definition(self) -> dict[str, Any]:
        return {"name": self.name, "title": self.title, "description": self.description,
                "inputSchema": self.input_schema,
                "annotations": {"title": self.title, "readOnlyHint": True, "destructiveHint": False,
                                "idempotentHint": True, "openWorldHint": False}}


class ProtocolError(Exception):
    """A request the protocol itself refuses, with the code it is refused with."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


@dataclass
class Session:
    """What a handshake-era client settled on.

    The pipe has one; the door has one per ``Mcp-Session-Id``.  A modern request
    ignores it entirely, as the revision requires.
    """

    version: str = ""
    client: dict[str, Any] = field(default_factory=dict)


def error(id_: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    body: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        body["data"] = data
    answer: dict[str, Any] = {"jsonrpc": "2.0", "error": body}
    if id_ is not None:
        answer["id"] = id_
    return answer


def is_modern(message: Mapping[str, Any]) -> bool:
    """Whether a request speaks the stateless revision: it names its version in ``_meta``."""
    params = message.get("params")
    meta = params.get("_meta") if isinstance(params, Mapping) else None
    return isinstance(meta, Mapping) and META_VERSION in meta


def tool_result(answer: Mapping[str, Any], *, failed: bool = False) -> dict[str, Any]:
    """A tool's answer as the protocol carries it.

    The spoken words come first as their own text, because that is what a
    voice reads; the whole answer follows as JSON text for a client that does
    not read ``structuredContent``, and as ``structuredContent`` for one that does.
    """
    spoken = str(answer.get("spoken") or "")
    content = [{"type": "text", "text": spoken}]
    content.append({"type": "text", "text": json.dumps(answer, ensure_ascii=False, default=str)})
    return {"content": content, "structuredContent": dict(answer), "isError": bool(failed)}


class Protocol:
    """Answers one decoded message at a time.  Safe to call from several threads."""

    def __init__(self, tools: Sequence[Tool], *, on_call: Callable[[str, Mapping[str, Any]], None] | None = None,
                 logger: Any = None) -> None:
        self.tools = list(tools)
        self._by_name = {tool.name: tool for tool in self.tools}
        self.on_call = on_call
        self.log = logger
        self._lock = threading.Lock()

    # -- entry -----------------------------------------------------------------

    def handle(self, message: Any, session: Session | None = None) -> dict[str, Any] | None:
        """The answer to one message; None when nothing is to be sent back."""
        session = session if session is not None else Session()
        if not isinstance(message, Mapping) or message.get("jsonrpc") != "2.0":
            return error(None, INVALID_REQUEST, "not a JSON-RPC 2.0 message")
        method = message.get("method")
        if "id" not in message:
            # A notification: initialized, cancelled, or one this server does
            # not know.  None of them is answered.
            return None
        id_ = message.get("id")
        if id_ is None or isinstance(id_, bool) or not isinstance(id_, (str, int)):
            return error(None, INVALID_REQUEST, "a request needs a string or number id")
        if not isinstance(method, str):
            return error(id_, INVALID_REQUEST, "a request needs a method")
        params = message.get("params") or {}
        if not isinstance(params, Mapping):
            return error(id_, INVALID_PARAMS, "params must be an object")
        try:
            modern = is_modern(message)
            if modern:
                self._check_modern(params)
            result = self._dispatch(method, params, session, modern=modern)
        except ProtocolError as exc:
            return error(id_, exc.code, exc.message, exc.data)
        except Exception as exc:  # noqa: BLE001 - one bad request never ends the server
            if self.log is not None:
                self.log.warning("request failed method=%s error=%s", method, exc, exc_info=True)
            return error(id_, INTERNAL_ERROR, f"Compass could not answer: {exc}")
        if modern:
            result = {"resultType": "complete", **result}
            result.setdefault("_meta", {})[META_SERVER_INFO] = server_info()
        return {"jsonrpc": "2.0", "id": id_, "result": result}

    def _check_modern(self, params: Mapping[str, Any]) -> None:
        meta = params.get("_meta") or {}
        version = meta.get(META_VERSION)
        if version != MODERN:
            raise ProtocolError(UNSUPPORTED_VERSION, "Unsupported protocol version",
                                {"supported": [MODERN], "requested": version})
        if META_CAPABILITIES not in meta:
            raise ProtocolError(INVALID_PARAMS, f"_meta is missing {META_CAPABILITIES}")

    # -- methods ---------------------------------------------------------------

    def _dispatch(self, method: str, params: Mapping[str, Any], session: Session, *, modern: bool) -> dict[str, Any]:
        if method == "initialize":
            return self._initialize(params, session)
        if method == "server/discover":
            return {"supportedVersions": [MODERN], "capabilities": self.capabilities(),
                    "instructions": INSTRUCTIONS}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [tool.definition() for tool in self.tools]}
        if method == "tools/call":
            return self._call(params)
        raise ProtocolError(METHOD_NOT_FOUND, f"Method not found: {method}")

    @staticmethod
    def capabilities() -> dict[str, Any]:
        return {"tools": {"listChanged": False}}

    def _initialize(self, params: Mapping[str, Any], session: Session) -> dict[str, Any]:
        asked = str(params.get("protocolVersion") or "")
        version = asked if asked in LEGACY else LEGACY[0]
        with self._lock:
            session.version = version
            session.client = dict(params.get("clientInfo") or {})
        return {"protocolVersion": version, "capabilities": self.capabilities(),
                "serverInfo": server_info(), "instructions": INSTRUCTIONS}

    def _call(self, params: Mapping[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        tool = self._by_name.get(str(name)) if isinstance(name, str) else None
        if tool is None:
            raise ProtocolError(INVALID_PARAMS, f"Unknown tool: {name}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, Mapping):
            raise ProtocolError(INVALID_PARAMS, "arguments must be an object")
        if self.on_call is not None:
            try:
                self.on_call(tool.name, arguments)
            except Exception:                                    # noqa: BLE001 - a log line never stops an answer
                pass
        try:
            return tool_result(tool.handler(arguments))
        except ValueError as exc:
            # A question asked wrongly - a count that is not a number - is the
            # asker's to fix, so it comes back as a tool error the model can read.
            return tool_result({"spoken": str(exc), "rows": []}, failed=True)


__all__ = ["Protocol", "Tool", "Session", "ProtocolError", "tool_result", "is_modern", "error",
           "server_info", "MODERN", "LEGACY", "INSTRUCTIONS", "SERVER_NAME",
           "PARSE_ERROR", "INVALID_REQUEST", "METHOD_NOT_FOUND", "INVALID_PARAMS",
           "INTERNAL_ERROR", "UNSUPPORTED_VERSION", "META_VERSION", "META_CAPABILITIES"]
