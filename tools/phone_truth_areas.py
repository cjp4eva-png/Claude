"""Phone 1, section 1's truth on his real records (run by ``tools/phone_truths.py areas``).

For EVERY keyed area the account and holdings records carry - every row kind of
the newest whole account record, of the newest holdings read's account part, of
the newest holdings record, and of the newest trading post record - the address
it came from, and whether the live layer in recorded mode returns what Compass
recorded.  "What Compass recorded" is read here straight from the raw rows,
apart from the live layer's own reading of them, so the two can disagree.

Then a server error and a timeout, each answered from Compass's record with the
record's age said, measured on the same real records.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

#: row kind -> the address it came from.  One row per address ("value" rows).
VALUE_KINDS = {
    "account": "account", "account_wvw": "account/wvw", "achievements": "account/achievements",
    "buildstorage": "account/buildstorage", "dailycrafting_done": "account/dailycrafting",
    "dungeons": "account/dungeons", "dyes": "account/dyes", "emotes": "account/emotes",
    "finishers": "account/finishers", "gliders": "account/gliders", "home_cats": "account/home/cats",
    "home_nodes": "account/home/nodes", "homestead_decorations": "account/homestead/decorations",
    "homestead_glyphs": "account/homestead/glyphs", "jadebots": "account/jadebots", "key": "tokeninfo",
    "luck": "account/luck", "mailcarriers": "account/mailcarriers", "mapchests": "account/mapchests",
    "masteries": "account/masteries", "minis": "account/minis", "mount_skins": "account/mounts/skins",
    "mount_types": "account/mounts/types", "novelties": "account/novelties", "outfits": "account/outfits",
    "progression": "account/progression", "pvp_heroes": "account/pvp/heroes", "pvp_standings": "pvp/standings",
    "pvp_stats": "pvp/stats", "raids": "account/raids", "recipes": "account/recipes", "skiffs": "account/skiffs",
    "skins": "account/skins", "titles": "account/titles", "wizardsvault_daily": "account/wizardsvault/daily",
    "wizardsvault_special": "account/wizardsvault/special", "wizardsvault_weekly": "account/wizardsvault/weekly",
    "worldbosses": "account/worldbosses", "wallet": "account/wallet", "delivery": "commerce/delivery",
}


def _rows(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    import gzip

    opener = gzip.open if path.name.endswith(".gz") else open
    header: dict[str, Any] = {}
    rows = []
    with opener(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if "_compass" in row:
                header = row["_compass"]
            elif "_compass_end" not in row:
                rows.append(row)
    return header, rows


def _newest(folder: Path, job: str) -> Path:
    for path in sorted(folder.rglob("*.jsonl.gz"), reverse=True):
        header, _ = _rows(path)
        if header.get("job") == job:
            return path
    raise SystemExit(f"no record of the {job} job in {folder}")


def run(settings: Any) -> int:
    from compass.mcp.live import GameServers

    archive = Path(settings.storage.directory) / "market"
    servers = GameServers(key=None, archive_directory=settings.storage.directory, mode="recorded")
    whole = _newest(archive / "account", "account")
    fast = _newest(archive / "account", "holdings")
    holdings = sorted((archive / "holdings").rglob("*.jsonl.gz"))[-1]
    trades = sorted((archive / "transactions").rglob("*.jsonl.gz"))[-1]
    checks: list[tuple[str, str, str, bool, int, str]] = []

    def check(kind: str, address: str, record: Path, expected: Any, params: dict | None = None) -> None:
        reading = servers.read(address, params)
        same = reading.value == expected
        # The newest record that read this area may be newer than the one looked at
        # (the fast read also carries the wallet, the characters): say which.
        if not same and reading.record_file and Path(reading.record_file) != record:
            _, newer = _rows(Path(reading.record_file))
            note = f"answered from a newer record {Path(reading.record_file).name}"
        else:
            note = ""
        count = len(expected) if isinstance(expected, list) else 1
        checks.append((kind, "/v2/" + address, record.parent.name + "/" + record.name, same, count,
                       note or reading.words))

    for record in (whole, fast):
        header, rows = _rows(record)
        for row in rows:
            kind = row.get("kind")
            if kind in VALUE_KINDS and "value" in row:
                expected = row["value"]
                if kind == "key" and isinstance(expected, dict):
                    expected = {k: v for k, v in expected.items() if k != "id"}
                check(kind, VALUE_KINDS[kind], record, expected)
        kinds = {r.get("kind") for r in rows}
        if "armory" in kinds:
            check("armory", "account/legendaryarmory", record,
                  [{"id": r["item_id"], "count": r["count"]} for r in rows if r.get("kind") == "armory"])
        if "wizardsvault_listing" in kinds:
            check("wizardsvault_listing", "account/wizardsvault/listings", record,
                  [{k: v for k, v in r.items() if k != "kind"} for r in rows if r.get("kind") == "wizardsvault_listing"])
        if "mastery_points" in kinds:
            one = next(r for r in rows if r.get("kind") == "mastery_points")
            check("mastery_points", "account/mastery/points", record, {"totals": one.get("totals"),
                                                                       "unlocked": one.get("unlocked")})
        for row in rows:
            kind = row.get("kind")
            if kind == "guild":
                check("guild", f"guild/{row['id']}", record, row.get("value"))
            elif kind in ("character_record", "character_story", "character_hero_points", "character_sab"):
                part = {"character_record": "", "character_story": "/quests", "character_hero_points": "/heropoints",
                        "character_sab": "/sab"}[kind]
                check(kind, f"characters/{row['name']}{part}", record, row.get("value"))
        if "pvp_game" in kinds:
            check("pvp_game", "pvp/games", record,
                  [r["value"] for r in rows if r.get("kind") == "pvp_game"], {"ids": "all"})
        if "character" in kinds:
            names = next((r.get("names") for r in rows if r.get("kind") == "area" and r.get("area") == "characters"),
                         None)
            check("area characters (names)", "characters", record, names)
            worn: dict[str, list] = {}
            for r in rows:
                if r.get("kind") == "equipped":
                    worn.setdefault(r["character"], []).append(
                        {"id": r["item_id"], "slot": r.get("slot"), "location": r.get("location"),
                         "upgrades": r.get("upgrades") or [], "infusions": r.get("infusions") or [],
                         "count": r.get("count")})
            summary = [{"name": r.get("name"), "level": r.get("level"), "profession": r.get("profession"),
                        "race": r.get("race"), "age": r.get("age_seconds"), "last_modified": r.get("last_modified"),
                        "crafting": r.get("crafting") or [], "equipment": worn.get(str(r.get("name")), [])}
                       for r in rows if r.get("kind") == "character"]
            check("character + equipped + socketed", "characters", record, summary, {"ids": "all"})
    header, rows = _rows(holdings)
    for location, address in (("materials", "account/materials"), ("bank", "account/bank"),
                              ("shared", "account/inventory")):
        expected = []
        for r in rows:
            if r.get("kind") is None and r.get("location") == location and r.get("item_id") is not None:
                slot = {"id": r["item_id"], "count": r["count"]}
                for extra in ("binding", "bound_to"):
                    if r.get(extra):
                        slot[extra] = r[extra]
                expected.append(slot)
        check(f"holding rows, {location}", address, holdings, expected)
    characters = sorted({r.get("character") for r in rows if r.get("location") == "character"})
    for name in characters:
        expected = []
        for r in rows:
            if r.get("location") == "character" and r.get("character") == name:
                slot = {"id": r["item_id"], "count": r["count"]}
                for extra in ("binding", "bound_to"):
                    if r.get(extra):
                        slot[extra] = r[extra]
                expected.append(slot)
        check("holding rows, character bags", f"characters/{name}/inventory", holdings, expected)
    header, rows = _rows(trades)
    for kind, address in (("current_buy", "commerce/transactions/current/buys"),
                          ("current_sell", "commerce/transactions/current/sells")):
        if any(r.get("kind") == "area" and r.get("area") == kind for r in rows):
            check(kind, address, trades, [{k: v for k, v in r.items() if k != "kind"}
                                          for r in rows if r.get("kind") == kind])

    width = max(len(c[1]) for c in checks)
    held = sum(1 for c in checks if c[3])
    print(f"records: whole account {whole.parent.name}/{whole.name}; its fast part {fast.parent.name}/{fast.name}; "
          f"holdings {holdings.parent.name}/{holdings.name}; trading post {trades.parent.name}/{trades.name}")
    kinds = {}
    for kind, address, record, same, count, note in checks:
        kinds.setdefault(kind, []).append(same)
    for kind, address, record, same, count, note in checks:
        if kind in ("guild", "character_record", "character_story", "character_hero_points", "character_sab",
                    "holding rows, character bags"):
            continue
        print(f"  {'SAME' if same else 'DIFF'}  {kind:34s} {address:{width}s} {count:>6,} {note}")
    for kind in ("guild", "character_record", "character_story", "character_hero_points", "character_sab",
                 "holding rows, character bags"):
        if kind in kinds:
            print(f"  {'SAME' if all(kinds[kind]) else 'DIFF'}  {kind:34s} one address each: "
                  f"{sum(kinds[kind])} of {len(kinds[kind])} the same")
    print(f"{held} of {len(checks)} readings return what Compass recorded; {len(kinds)} row kinds")

    # -- a server error and a timeout, on the same real records ------------------------------------
    from gw2api.errors import TransportError
    from gw2api.transport import Headers, HTTPResponse

    class Broken:
        def __init__(self, status=None, delay=0.0):
            self.status, self.delay = status, delay

        def request(self, method, url, *, headers=None, timeout=30.0):  # noqa: ANN001
            if self.delay:
                time.sleep(min(self.delay, timeout))
                raise TransportError("timed out", url=url)
            return HTTPResponse(status=self.status, url=url, headers=Headers({}), body=b'{"text":"ErrUnavailable"}')

    fake_key = "not-his-key-0000-0000-0000-000000000000-0000-0000-0000-000000000000"
    for label, transport, timeout in (("server error 503", Broken(503), 6.0),
                                      ("timeout", Broken(delay=10.0), 2.0)):
        servers = GameServers(key=fake_key, archive_directory=settings.storage.directory, transport=transport,
                              timeout=timeout)
        for address in ("account/wallet", "account/masteries", "account/materials"):
            started = time.perf_counter()
            reading = servers.read(address)
            took = time.perf_counter() - started
            print(f"  {label:17s} {address:20s} answered in {took:5.2f} s {reading.source:6s} "
                  f"{reading.words}; why: {reading.why_not_live}")
    return 0 if held == len(checks) else 1
