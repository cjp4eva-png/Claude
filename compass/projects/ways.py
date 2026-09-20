"""The ways of getting the rest of a step, for the plan line's own fold.

The Item screen's Get more tab already answers "how do I get more of this"; a
plan line asks the same question about the shortfall it is short.  This works it
out from the same places: the wiki's acquisition facts, which say which vendors
sell it and what they charge, the vendor offers the cost model itself walks,
which carry the caps and the requirements, and the plan line's own route, which
is what Compass is doing today.

What it will not do is guess.  A vendor's weekly or seasonal limit is what turns
"needs 3,170 Magnetite Shard" into "32 weeks", and the arithmetic behind it is
``pace_of`` in the cost model, not a second sum written here: when a route note
and a fold disagree about a pace there is no way to tell which one is right.

A vendor who is not there is not a way.  An offer the cost model shuts because a
festival is not running never reaches the fold at all, and the next cheapest way
takes its place.  When a festival is on, ``gates.shut_now`` says so and its ways
count again - in the fold and on the route together, because both ask it.
"""

from __future__ import annotations

from ..account import vault_short_words

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from ..graph.curated import pace_of
from ..graph.gates import shut_now
from ..graph.model import format_gold

#: The fold shows three: more than that and it stops being a glance.
SHOWN = 3

#: What a project can be planned for.  Named here as well as on the project so
#: a way can be chosen without loading the store.
CHEAPEST, FASTEST = "cheapest", "fastest"

IN_USE = "in use"
LET_COMPASS_CHOOSE = "let Compass choose"
USE_THIS = "use this"
#: What the cost column says when a way costs no coin at all.  "0 in coin" was
#: a number about the wrong thing: what it costs is the currency beside it
#: (block 11, section 7, his item 11).
NO_COIN = ""
#: Why a seller has no chat code, in the two cases the data actually has (his
#: item 27; measured in block 10: 392 of 2,056 current sellers have no
#: coordinates, 19 of them in World versus World).
NO_WAYPOINT_WVW = "no waypoint: you enter WvW from its own panel"
NO_WAYPOINT = "no waypoint on record"
NOW = "now"
NOT_MEASURED = ""
#: What the grey line says when a way costs a currency he is short of.
SHORT = "needs {need:,} {currency}, you have {have:,}"
#: ...and what its time column says when nobody has measured how fast he earns
#: that currency.  A way he cannot pay for today does not happen "now", and
#: saying it does is the one thing a time column must never do.
SHORT_BY = "short by {many:,} {currency}"
#: A way that takes longer than the project has is listed and never chosen.
TOO_LONG = "longer than {project}'s {days}"
#: The Wizard's Vault's cap is counted in seasons, and a season is not a number
#: of days: it is set by ArenaNet and the next one's length is not published.
A_SEASON = "season"
MORE_THAN_ONE_SEASON = "more than one season"

#: How the Wizard's Vault appears as a vendor, spelled as the cost model spells it.
_THE_VAULT = "wizard's vault"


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
    #: What follows the waypoint chip: how many he may have, and what the
    #: vendor charges.  Kept apart from ``words`` so the chip sits beside the
    #: place it belongs to instead of at the end of the line.
    after: str = ""
    days: int | None = None
    too_long: str = ""
    in_use: bool = False
    #: How much of the currency this way wants, when it wants one, and which
    #: currency that is: what orders the ways that have no coin price at all,
    #: and what a line planned this way says it costs.
    wants: int = 0
    currency: str = ""
    #: How many of that currency he is still missing, and which it is.  Nought
    #: means he has enough, or that nobody has read the wallet.
    short_by: int = 0
    short_currency: str = ""
    #: How much of what it is paid in he actually holds, beside the cost
    #: (block 11, section 7).  -1 where nobody has read the wallet.
    holds: int = -1
    #: Why this seller has no chat code, where he has none (his item 27).
    no_code: str = ""
    #: How many ways there were before this list was cut to three, so the fold
    #: can say where the rest of them are (block 11, section 6).
    of_many: int = 0

    @property
    def cost_words(self) -> str:
        """What this way costs, in whatever it is paid in.

        Coin where there is a coin price; otherwise the currency and how much
        of it; and nothing at all where it is neither, because a way that is
        earned says so in its own words.
        """
        if self.copper is not None:
            return format_gold(self.copper)
        if self.wants and self.currency:
            return f"{self.wants:,} {self.currency}"
        return ""

    @property
    def you_have_words(self) -> str:
        """What he holds of what it is paid in, beside the cost."""
        if not self.currency or self.holds < 0:
            return ""
        return f"{self.holds:,}"

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "words": self.words, "copper": self.copper,
                "cost": self.cost_words, "you_have": self.you_have_words,
                "no_code": self.no_code,
                # Written here, not in the browser: the plan's own columns are
                # written here too, and one gold is spelled one way.
                "coin": format_gold(self.copper) if self.copper is not None else NO_COIN,
                "time": self.time, "short": self.short, "place": self.place,
                "waypoint": self.waypoint, "after": self.after,
                "wants": self.wants, "currency": self.currency,
                "short_by": self.short_by, "short_currency": self.short_currency,
                "days": self.days, "too_long": self.too_long,
                "in_use": self.in_use, "of_many": self.of_many,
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


def _same_vendor(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


def _is_the_vault(offer: Any) -> bool:
    return _THE_VAULT in str(getattr(offer, "vendor_name", "") or "").lower()


def offers_for(graph: Any, item_id: int | None) -> dict[str, Any]:
    """The cost model's own offers for this thing, by vendor name.

    They are what carries a cap, a requirement and the coordinates a waypoint is
    worked out from; the wiki carries the vendor and the price and says nothing
    about how often he may buy.
    """
    curated = getattr(graph, "curated", None)
    if curated is None or item_id is None:
        return {}
    try:
        found = curated.vendor_offers(int(item_id))
    except Exception:                                   # noqa: BLE001 - no offer is an answer
        return {}
    return {_same_vendor(o.vendor_name): o for o in found}


def _offer_waypoint(graph: Any, item_id: int | None, offer: Any) -> str:
    """The chat code for where this vendor stands, from the two sources the
    route itself uses: gw2.app's waypoint for the vendor, else the map data."""
    if offer is None:
        return ""
    gw2app = getattr(graph, "gw2app", None)
    if gw2app is not None and item_id is not None:
        try:
            theirs = gw2app.vendor_waypoint(int(item_id), offer.vendor_name)
        except Exception:                               # noqa: BLE001 - no waypoint is an answer
            theirs = None
        if theirs is not None and getattr(theirs, "chat_link", ""):
            return str(theirs.chat_link)
    places = getattr(graph, "places", None)
    if places is not None:
        try:
            said = places.describe(offer.locations, offer.x, offer.y) or ""
        except Exception:                               # noqa: BLE001
            said = ""
        found = re.search(r"nearest waypoint .*?(\[&[^\]]+\])", said)
        if found:
            return found.group(1)
    return ""


def _a_day(many: int) -> str:
    return "one a day" if many == 1 else f"{many:,} a day"


def cap_words(pace: Any, vault_limit: int | None = None) -> str:
    """"10 a week", "one a day", "60 a season" - how many of these he may have."""
    if vault_limit is not None:
        return f"{vault_limit:,} a {A_SEASON}"
    if pace is None:
        return ""
    if pace.every == "day":
        said = _a_day(pace.many)
        return said if pace.sellers <= 1 else f"{said} at each of {pace.sellers:,}"
    return f"{pace.many:,} a week"


def _days_words(days: int) -> str:
    return "1 day" if days == 1 else f"{days:,} days"


def time_words(pace: Any, *, vault_limit: int | None = None, purchases: int = 0,
               season: str = "") -> str:
    """How long this way takes, in the pace's own words.

    A way nothing caps is a way he can walk this minute, and says so rather than
    leaving the column empty for him to wonder about.
    """
    if vault_limit is not None:
        if purchases > vault_limit:
            return f"{MORE_THAN_ONE_SEASON} · {season}" if season else MORE_THAN_ONE_SEASON
        return NOW
    if pace is None:
        return NOW
    if pace.every == "day":
        return f"{_days_words(pace.days)}, {_a_day(pace.many)}"
    return "1 week" if pace.periods == 1 else f"{pace.periods:,} weeks"


def _days_of(pace: Any, vault_limit: int | None, purchases: int) -> int | None:
    """How many days this way takes, for choosing between ways.

    None where it cannot be counted: a season's length is ArenaNet's to set and
    the next one's is not published, so "more than one season" is a length
    nobody here knows, and a way carrying it is never called the fastest.
    """
    if vault_limit is not None:
        return 0 if purchases <= vault_limit else None
    return 0 if pace is None else pace.days


def vendor_ways(step: str, short: int, *, data: Any, account: Any = None,
                currencies: Mapping[int, str] | None = None,
                waypoints: Mapping[str, str] | None = None,
                graph: Any = None, item_id: int | None = None,
                earn_pace: Mapping[str, float] | None = None) -> list[Way]:
    """Every vendor the wiki records for this thing, and what each would cost.

    Historical vendors are left out: a road that closed is not a way.  So is a
    vendor the cost model shuts today - a festival trader while the festival is
    off - because a way he cannot take is not one of his three.
    """
    if data is None or short <= 0:
        return []
    offers = offers_for(graph, item_id)
    vault = getattr(graph, "vault", None)
    season = vault.ending_words(this_one=True) if (vault is not None and vault.loaded) else ""
    limits = (getattr(account, "vault_limits", None) or {}) if account is not None else {}
    # And whether the read those caps came from was the whole list.  A cap that
    # is missing because ArenaNet answered short is not "no cap", and a line
    # that shows the difference as though it were a fact is the fault here.
    short_read = vault_short_words(account, getattr(vault, "listings", 0) if vault is not None else 0)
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
        offer = offers.get(_same_vendor(who))
        if offer is not None and shut_now(offer.requirement):
            continue
        # How many he would need of each thing the vendor asks for, and how far
        # short he is of the first of them.
        said: list[str] = []
        asks: list[str] = []
        first = 0
        paid_in = ""
        missing = 0
        missing_currency = ""
        holds = -1
        for currency, each in costs:
            asks.append(f"for {currency}")
            needed = each * short
            if not first:
                first, paid_in = needed, currency
            held = _wallet(account, currencies or {}, currency)
            if held is not None and currency == paid_in and holds < 0:
                holds = int(held)
            if held is not None and held < needed:
                said.append(SHORT.format(need=needed, currency=currency, have=held))
                if not missing:
                    missing, missing_currency = needed - held, currency
        purchases = short if offer is None else -(-short // max(1, offer.quantity))
        pace = pace_of(offer, purchases) if offer is not None else None
        vault_limit = (limits.get(int(item_id)) if offer is not None and item_id is not None
                       and _is_the_vault(offer) else None)
        when = time_words(pace, vault_limit=vault_limit, purchases=purchases, season=season)
        waiting = _days_of(pace, vault_limit, purchases)
        # Only where the vendor's own answer was "now".  A vendor with a weekly
        # cap already says "32 weeks", and that is a real wait worked out from a
        # real limit; replacing it would throw away the better number.  "Now" is
        # the one that is true of the vendor and false of him.
        if missing and when == NOW:
            when, waiting = _earning_time(missing, missing_currency, earn_pace)
        found.append(Way(
            key=f"vendor:{who}",
            words=", ".join(p for p in (who, where) if p),
            copper=None,
            place=where,
            waypoint=(waypoints or {}).get(where, "") or _offer_waypoint(graph, item_id, offer),
            after=", ".join(p for p in (cap_words(pace, vault_limit),
                                        short_read if (short_read and offer is not None
                                                       and _is_the_vault(offer)) else "",
                                        *asks[:1]) if p),
            time=when, days=waiting,
            short="; ".join(said),
            no_code="; ".join(_no_code(where, (waypoints or {}).get(where, "")
                                       or _offer_waypoint(graph, item_id, offer))),
            wants=first, currency=paid_in, holds=holds,
            short_by=missing, short_currency=missing_currency))
    return found


def _no_code(where: str, waypoint: str) -> list[str]:
    """Why a seller has no chat code, where he has none (his item 27).

    Two cases and no third: a place he enters from its own panel, and a place
    nobody has written coordinates down for.
    """
    if waypoint:
        return []
    if "world vs" in str(where or "").lower() or "world versus" in str(where or "").lower():
        return [NO_WAYPOINT_WVW]
    return [NO_WAYPOINT]


def _earning_time(missing: int, currency: str,
                  earn_pace: Mapping[str, float] | None) -> tuple[str, int | None]:
    """How long a way he cannot pay for yet actually takes.

    A vendor with nothing to wait for sells "now", and that is true of the
    vendor and false of him: he has not got the Elegy Mosaics.  So the time of
    such a way is the time of earning what he is short of - at the pace the
    plan has measured for that currency, when it has one - and otherwise the
    plain fact that he is short, which is not a number of days and never
    pretends to be.  Whichever it is, "fastest" compares it like any other:
    a number of days is ranked, and words that are not a number are not.
    """
    rate = (earn_pace or {}).get(currency)
    if rate:
        days = int(-(-missing // max(1, int(rate))))              # ceiling
        return f"{days:,} d", days
    return SHORT_BY.format(many=missing, currency=currency), None


def seller_of(way: Way) -> str:
    """Which NPC a row is about, or "" when it is about nobody.

    A vendor row says so in its key.  The plan's own row says it in its words -
    the route it took reads "bought from <name>, <where>" - so it is read back
    out of them when a vendor of that name is on the list.
    """
    return _same_vendor(way.key[len("vendor:"):]) if way.key.startswith("vendor:") else ""


def one_row_per_seller(found: Sequence[Way]) -> list[Way]:
    """Two rows naming one NPC folded into one, keeping the first's place.

    The plan's own route and the wiki's vendor are often the same offer read off
    two sources, and they came out as two rows: Legendary Retired Commander Burn
    Razor stood at number 1 ("in use") and again at number 3 ("for Testimony of
    Castoran Heroics") under each of Warbringer's three essences.  His ruling
    (list item 11): "we should show the multiple NPCs that sell them, but the
    same NPC should not show up twice, thats an error."

    The first row keeps its place and its "in use" mark and takes from the
    second whatever it has not got of its own - the price in its own currency,
    the place, the waypoint, the cap - so nothing is lost and nobody is listed
    twice.  A row about no NPC at all (a craft, the trading post, an earn) is
    never folded into anything: there is nobody for it to be the same as.
    """
    out: list[Way] = []
    sellers: dict[str, Way] = {}
    for way in found:
        name = seller_of(way)
        if not name:
            out.append(way)
            continue
        already = sellers.get(name) or _the_row_whose_route_is_this_vendor(out, name)
        if already is None:
            sellers[name] = way
            out.append(way)
        else:
            sellers.setdefault(name, already)
            _take_what_is_missing(already, way)
    return out


def _the_row_whose_route_is_this_vendor(out: Sequence[Way], name: str) -> Way | None:
    """The plan's own row, when the route it is walking is this vendor's offer."""
    for way in out:
        if way.key == "plan" and name and name in _same_vendor(way.words):
            return way
    return None


def _take_what_is_missing(kept: Way, other: Way) -> None:
    """Fill the kept row's empty columns from the row being folded into it."""
    for named in ("place", "waypoint", "after", "currency", "short", "short_currency"):
        if not getattr(kept, named, "") and getattr(other, named, ""):
            setattr(kept, named, getattr(other, named))
    if not kept.wants and other.wants:
        kept.wants = other.wants
    if not kept.short_by and other.short_by:
        kept.short_by = other.short_by
    if kept.days is None and other.days is not None:
        kept.days, kept.time = other.days, kept.time or other.time


#: How a plan line introduces the route for the part he has not got.
_THE_REST = re.compile(r"obtaining the other [\d,]+:\s*(.+)$", re.I)


def _line_days(line: Any) -> int | None:
    """The wait this line already carries, when it carries one.

    None where the line's own time is not a number of days - an open-ended earn
    whose pace has never been measured takes as long as it takes, and a way that
    long cannot be called the shortest.
    """
    days = int(getattr(line, "chain_days", 0) or 0) or int(getattr(line, "lead_days", 0) or 0)
    return days or None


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
    # A way he pays coin for is a way he can walk this minute.  Anything else
    # keeps the line's own time, which is where its pace was already worked out;
    # a line with neither is a way nothing holds up, and says so.
    said = str(getattr(line, "time", "") or "").strip()
    return Way(key="plan", words=head, copper=copper,
               time=NOW if copper is not None else (said or NOW),
               days=0 if copper is not None else _line_days(line),
               waypoint=(list(getattr(line, "waypoints", ()) or [""]) or [""])[0],
               in_use=True)


def fastest_of(found: Sequence[Way], days: int | None) -> Way | None:
    """The shortest way that fits inside what the project has, coin to break a tie.

    A way whose length nobody knows cannot be called the shortest, and a way
    longer than the project has is listed and never chosen.
    """
    fits = [w for w in found if w.days is not None and (days is None or w.days <= days)]
    if not fits:
        return None
    return min(fits, key=lambda w: (w.days if w.days is not None else 1 << 30,
                                    w.copper if w.copper is not None else 1 << 62))


def ways_for(line: Any, *, data: Any = None, account: Any = None,
             currencies: Mapping[int, str] | None = None,
             waypoints: Mapping[str, str] | None = None,
             project: str = "", days: int | None = None,
             picked: Mapping[str, Any] | None = None,
             graph: Any = None, plan_for: str = CHEAPEST,
             earn_pace: Mapping[str, float] | None = None) -> list[Way]:
    """The ways this line could be done, cheapest by coin first.

    The way Compass is using leads unless he has picked another or the project
    is planned for speed; a way that takes longer than the project has says so
    and is never the one in use.
    """
    short = max(0, int(getattr(line, "need", 0) or 0) - int(getattr(line, "have", 0) or 0))
    found: list[Way] = []
    mine = plan_way(line)
    if mine is not None:
        found.append(mine)
    found.extend(vendor_ways(str(getattr(line, "step", "") or ""), short, data=data,
                             account=account, currencies=currencies, waypoints=waypoints,
                             graph=graph, item_id=getattr(line, "item_id", None),
                             earn_pace=earn_pace))
    # One row per seller, before anything is sorted or cut to three: the plan's
    # own route and the wiki's vendor are one offer read off two sources.
    found = one_row_per_seller(found)
    # Cheapest by coin: the ways that have a coin price, cheapest first; then
    # the ways that cost a currency instead, by how much of it they want.  "0 in
    # coin" is not cheaper than 643 gold - it is a different question, and a
    # question he cannot answer until he has the Astral Acclaim.
    found.sort(key=lambda w: (0 if w.copper is not None else 1,
                              w.copper if w.copper is not None else w.wants))
    for way in found:
        if way.days is not None and days is not None and way.days > days:
            way.too_long = TOO_LONG.format(project=project, days=days)
    altogether = len(found)
    found = found[:SHOWN] if len(found) > SHOWN else found
    for way in found:
        way.of_many = altogether
    chosen = str((picked or {}).get("key") or "")
    if chosen:
        for way in found:
            way.in_use = way.key == chosen
    elif plan_for == FASTEST:
        quickest = fastest_of(found, days)
        if quickest is not None:
            for way in found:
                way.in_use = way is quickest
    for number, way in enumerate(found, start=1):
        way.key = way.key or f"way:{number}"
    return found


def fold_words(short: int, of_many: int = 0) -> str:
    """The line above the ways: what they are ways of getting.

    And where the rest of them are, when the list was cut: thirteen sellers
    take a Case of Captured Lightning off him and three of them fit on a row
    (block 11, section 6).
    """
    said = f"the three cheapest ways for the other {short:,}, by coin"
    if of_many and of_many > SHOWN:
        said += f" \u00b7 all {of_many:,} are on the Get more tab"
    return said


__all__ = ["Way", "ways_for", "vendor_ways", "plan_way", "fold_words", "fastest_of",
           "one_row_per_seller", "seller_of",
           "cap_words", "time_words", "offers_for", "SHOWN", "CHEAPEST", "FASTEST",
           "IN_USE", "USE_THIS", "LET_COMPASS_CHOOSE", "NO_COIN", "SHORT", "TOO_LONG",
           "NOW", "SHORT_BY", "MORE_THAN_ONE_SEASON"]
