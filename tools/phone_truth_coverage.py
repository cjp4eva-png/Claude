"""Phone 1, section 2's coverage truth, on his real data (``tools/phone_truths.py coverage``).

Every keyed address in the API's own list (https://api.guildwars2.com/v2.json)
and every record kind Compass keeps, each with the look-up that reads it - found
by running every look-up on his data in recorded mode and watching which
addresses each one actually reads, not by a table written by hand.  An address
no specific look-up reads is still reachable through ``game_api``, and says so.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

#: Every record kind Compass keeps, where it lives, and the look-up that reads it.
#: Checked below by calling that look-up and seeing an answer come back.
RECORD_KINDS: tuple[tuple[str, str, str, dict[str, Any]], ...] = (
    ("prices (every 5 min)", "archive/market/prices", "item", {"item": "Glob of Ectoplasm"}),
    ("order books, every item (hourly)", "archive/market/listings", "market", {"item": "Glob of Ectoplasm"}),
    ("order books, the watch lane (every 5 min)", "archive/market/listings-watch", "market",
     {"item": "Glob of Ectoplasm"}),
    ("the gem exchange", "archive/market/exchange", "market", {"item": "gems"}),
    ("holdings (every 10 min)", "archive/market/holdings", "account", {"area": "bank"}),
    ("the account (every 30 min) and its fast part", "archive/market/account", "account", {"area": "achievements"}),
    ("trading post transactions (every 6 min)", "archive/market/transactions", "trades", {"days": 90}),
    ("the price history (the five-minute series)", "state/market/series", "market", {"item": "Glob of Ectoplasm"}),
    ("positions", "state/positions/<day>.jsonl", "where_am_i", {}),
    ("the game's sessions", "state/positions/game-sessions.jsonl", "account", {"area": "game sessions"}),
    ("drops (Compass's drop record)", "state/drops/drops.jsonl", "drops", {}),
    ("your projects", "state/projects/projects.json", "project_status", {}),
    ("what you earn by playing", "state/projects/earned-by-playing.json", "account", {"area": "earned by playing"}),
    ("your own list", "state/command-center/mine.json", "account", {"area": "your list"}),
    ("your watch list", "state/market/watch.json", "market_now", {}),
    ("what you hold back", "state/ledger/holdbacks.json", "account", {"area": "held back"}),
    ("your alerts", "state/alerts/alerts.json", "account", {"area": "alerts"}),
    ("the forge questions you answered", "state/recipes/seen-questions.json", "account", {"area": "forge questions"}),
    ("the recipes you told Compass", "state/recipes/you-told-me.jsonl", "account",
     {"area": "recipes you told compass"}),
    ("your trails", "state/trails/trails.json", "account", {"area": "trails"}),
    ("the gem store things you watch", "state/market/gemstore-stars.json", "account", {"area": "gem store stars"}),
    ("the gem store as read", "state/market/gemstore-states.json", "account", {"area": "gem store"}),
    ("the health of the programs", "state/*/health files", "health", {}),
)


def run(questions: Any) -> int:
    from compass.mcp import live
    from compass.mcp.lookups import AREA_WORDS

    servers = questions.servers
    seen: dict[str, set[str]] = defaultdict(set)
    current = {"tool": ""}
    original = servers.read

    def watching(address: str, params: Any = None):  # noqa: ANN202
        path, _ = live.split_address(address)
        seen[live.template_of(path)].add(current["tool"])
        return original(address, params)

    servers.read = watching                                    # type: ignore[method-assign]
    current["tool"] = "(the harness finding a character's name)"
    names, _ = questions.look.characters()
    one = names[0] if names else ""
    calls: list[tuple[str, dict[str, Any]]] = [("account", {"area": a}) for a in AREA_WORDS]
    calls += [("account", {"area": a, "character": one}) for a in
              ("bags", "gear", "build", "crafting", "story", "hero points", "backstory", "training", "recipes", "sab")]
    calls += [("item", {"item": "Glob of Ectoplasm"}), ("trades", {"days": 30}),
              ("market", {"item": "Glob of Ectoplasm"}), ("market", {"item": "gems"}),
              ("story", {"season": "Path of Fire"}), ("unlock", {"thing": "griffon mount"}),
              ("where_am_i", {}), ("drops", {})]
    failed = []
    for tool, arguments in calls:
        current["tool"] = f"{tool}({', '.join(f'{k}={v}' for k, v in arguments.items())})"
        try:
            found = next(t for t in questions.tools() if t.name == tool).handler(dict(arguments))
            if not found.get("spoken"):
                failed.append(current["tool"])
        except Exception as exc:                                # noqa: BLE001 - counted and said
            failed.append(f"{current['tool']}: {exc}")
    servers.read = original                                    # type: ignore[method-assign]

    everything = list(live.KEYED_ADDRESSES) + list(live.TRADING_POST_LISTS) + [live.ONE_CHARACTER]
    print(f"KEYED ADDRESSES: the API's list names {len(live.KEYED_ADDRESSES)}; with the trading post's four lists "
          f"and one character whole, {len(everything)} addresses")
    only_game_api = []
    for template in everything:
        readers = sorted(seen.get(template, ()))
        if template in live.NOT_ACTIVE:
            said = "the game lists it as not active (answers nothing); game_api says so"
        elif template in live.NEVER_ASKED:
            said = "never asked: it makes a new key (game_api refuses it)"
        elif readers:
            said = "; ".join(_short(r) for r in readers[:4]) + (f" and {len(readers) - 4} more" if len(readers) > 4 else "")
        else:
            said = "game_api (any address, read only)"
            only_game_api.append(template)
        print(f"  /v2/{template:40s} {said}")
    print(f"  {len(everything) - len(only_game_api) - 2} read by a named look-up; "
          f"{len(only_game_api)} by game_api alone: {', '.join(only_game_api) or 'none'}; "
          f"2 never answered by the game (not active, or makes a key)")
    print("RECORD KINDS COMPASS KEEPS:")
    missing = []
    for what, where, tool, arguments in RECORD_KINDS:
        try:
            found = next(t for t in questions.tools() if t.name == tool).handler(dict(arguments))
            ok = bool(found.get("spoken"))
        except Exception as exc:                                # noqa: BLE001
            ok = False
            found = {"spoken": f"failed: {exc}"}
        if not ok:
            missing.append(what)
        print(f"  {'READ' if ok else 'MISSING'}  {what:48s} {where:44s} {tool}({', '.join(f'{k}={v}' for k, v in arguments.items())})")
    print(f"  archive/psna holds one day (2026-09-10) of a retired source (compass/pipeline.py RETIRED); nothing reads it")
    print(f"look-ups that failed: {len(failed)} {failed}")
    print(f"record kinds not reached: {len(missing)} {missing}")
    return 0 if not failed and not missing else 1


def _short(tool: str) -> str:
    return tool if len(tool) < 60 else tool[:57] + "..."
