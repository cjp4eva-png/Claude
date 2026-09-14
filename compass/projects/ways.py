"""The ways of getting the rest of a step, for the plan line's own fold.

The Item screen's Get more tab already answers "how do I get more of this"; a
plan line asks the same question about the shortfall it is short.  This works it
out from the same two places: the wiki's acquisition facts, which say which
vendors sell it and what they charge, and the plan line's own route, which is
what Compass is doing today.

What it will not do is guess.  A vendor's weekly or seasonal limit is what turns
"needs 3,170 Magnetite Shards" into "32 weeks", and where no dataset on this
machine records that limit the way says what it costs and leaves the time blank
rather than inventing a pace.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from ..graph.model import format_gold

#: The fold shows three: more than that and it stops being a glance.
SHOWN = 3

IN_USE = "in use"
LET_COMPASS_CHOOSE = "let Compass choose"
USE_THIS = "use this"
NO_COIN = "0 in coin"
NOW = "now"
NOT_MEASURED = ""
#: What the grey line says when a way costs a currency he is short of.
SHORT = "needs {need:,} {currency}, you have {have:,}"
#: A way that takes longer than the project has is listed and never chosen.
TOO_LONG = "longer than {project}'s {days}"


@dataclass
class Way:
    """One way of getting the rest of a step."""

    key: str
    words: str
    copper: int | None = None
    time: str = ""
    short: str = ""
    place: str = ""
    waypoint: str = ""
    days: int | None = None
    too_long: str = ""
    in_use: bool = False
    #: How much of the currency this way wants, when it wants one; what orders
    #: the ways that have no coin price at all.
    wants: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "words": self.words, "copper": self.copper,
                # Written here, not in the browser: the plan's own columns are
                # written here too, and one gold is spelled one way.
                "coin": format_gold(self.copper) if self.copper is not None else NO_COIN,
                "time": self.time, "short": self.short, "place": self.place,
                "waypoint": self.waypoint, "days": self.days, "too_long": self.too_long,
                "in_use": self.in_use,
                "action": LET_COMPASS_CHOOSE if self.in_use else USE_THIS,
                "state": IN_USE if self.in_use else ""}


def _costs(fact: Any) -> list[tuple[str, int]]:
    """What a vendor charges, as (currency, how many each).

    The wiki writes each cost as its own small JSON object; a vendor who wants
    two things wants both, so both are kept.
    """
    out: list[tuple[str, int]] = []
    for raw in (getattr(fact, "extra", None) or {}).get("Has item cost") or ():
        try:
            body = json.loads(raw)
        except (TypeError, ValueError):
            continue
        currency = ((body.get("Has item currency") or {}).get("item") or [""])[0]
        value = ((body.get("Has item value") or {}).get("item") or ["0"])[0]
        try:
            each = int(str(value).strip())
        except ValueError:
            continue
        if currency and each > 0:
            out.append((str(currency), each))
    return out


def _wallet(account: Any, currencies: Mapping[int, str], name: str) -> int | None:
    """How many of a currency he holds, or None when nobody has read the wallet."""
    if account is None or not account.area_observed("wallet"):
        return None
    by_name = {str(n).lower(): cid for cid, n in (currencies or {}).items()}
    found = by_name.get(name.strip().lower())
    return int(account.wallet.get(found, 0)) if found is not None else None


def vendor_ways(step: str, short: int, *, data: Any, account: Any = None,
                currencies: Mapping[int, str] | None = None,
                waypoints: Mapping[str, str] | None = None) -> list[Way]:
    """Every vendor the wiki records for this thing, and what each would cost.

    Historical vendors are left out: a road that closed is not a way.
    """
    if data is None or short <= 0:
        return []
    found: list[Way] = []
    for fact in data.for_page(step, group="acquisition"):
        if fact.property != "Sells item":
            continue
        extra = fact.extra or {}
        if str((extra.get("Is historical") or ["f"])[0]).lower() in ("t", "true", "yes"):
            continue
        who = (extra.get("Has vendor") or [""])[0]
        if not who:
            continue
        where = (extra.get("Located in") or [""])[0]
        costs = _costs(fact)
        if not costs:
            continue
        # How many he would need of each thing the vendor asks for, and how far
        # short he is of the first of them.
        said: list[str] = []
        asks: list[str] = []
        first = 0
        for currency, each in costs:
            asks.append(f"for {currency}")
            needed = each * short
            first = first or needed
            held = _wallet(account, currencies or {}, currency)
            if held is not None and held < needed:
                said.append(SHORT.format(need=needed, currency=currency, have=held))
        words = ", ".join(w for w in ([who, where] if where else [who]) + asks[:1] if w)
        found.append(Way(key=f"vendor:{who}", words=words, copper=None,
                         place=where, waypoint=(waypoints or {}).get(where, ""),
                         short="; ".join(said), wants=first))
    return found


#: How a plan line introduces the route for the part he has not got.
_THE_REST = re.compile(r"obtaining the other [\d,]+:\s*(.+)$", re.I)


def plan_way(line: Any) -> Way | None:
    """What Compass is doing for this line today, in the line's own words.

    A line that already uses some of what he holds says so first and names the
    route for the rest afterwards; the route is the way, not the holding.
    """
    how = str(getattr(line, "how", "") or "")
    if not how:
        return None
    head = how.split(";", 1)[0].strip()
    for clause in how.split(";"):
        found = _THE_REST.search(clause.strip())
        if found:
            head = found.group(1).strip()
            break
    copper = getattr(line, "get_copper", None)
    return Way(key="plan", words=head, copper=copper,
               time=NOW if copper is not None else "",
               waypoint=(list(getattr(line, "waypoints", ()) or [""]) or [""])[0],
               in_use=True)


def ways_for(line: Any, *, data: Any = None, account: Any = None,
             currencies: Mapping[int, str] | None = None,
             waypoints: Mapping[str, str] | None = None,
             project: str = "", days: int | None = None,
             picked: Mapping[str, Any] | None = None) -> list[Way]:
    """The ways this line could be done, cheapest by coin first.

    The way Compass is using leads unless he has picked another; a way that
    takes longer than the project has says so and is never the one in use.
    """
    short = max(0, int(getattr(line, "need", 0) or 0) - int(getattr(line, "have", 0) or 0))
    found: list[Way] = []
    mine = plan_way(line)
    if mine is not None:
        found.append(mine)
    found.extend(vendor_ways(str(getattr(line, "step", "") or ""), short, data=data,
                             account=account, currencies=currencies, waypoints=waypoints))
    # Cheapest by coin: the ways that have a coin price, cheapest first; then
    # the ways that cost a currency instead, by how much of it they want.  "0 in
    # coin" is not cheaper than 643 gold - it is a different question, and a
    # question he cannot answer until he has the Astral Acclaim.
    found.sort(key=lambda w: (0 if w.copper is not None else 1,
                              w.copper if w.copper is not None else w.wants))
    for way in found:
        if way.days is not None and days is not None and way.days > days:
            way.too_long = TOO_LONG.format(project=project, days=days)
    chosen = str((picked or {}).get("key") or "")
    if chosen:
        for way in found:
            way.in_use = way.key == chosen
    for number, way in enumerate(found, start=1):
        way.key = way.key or f"way:{number}"
    return found[:SHOWN] if len(found) > SHOWN else found


def fold_words(short: int) -> str:
    """The line above the ways: what they are ways of getting."""
    return f"the three cheapest ways for the other {short:,}, by coin"


__all__ = ["Way", "ways_for", "vendor_ways", "plan_way", "fold_words", "SHOWN",
           "IN_USE", "USE_THIS", "LET_COMPASS_CHOOSE", "NO_COIN", "SHORT", "TOO_LONG"]
