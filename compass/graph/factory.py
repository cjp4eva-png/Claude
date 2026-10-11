"""One place that builds the graph from settings, so the command line and the
recorder load the same data the same way."""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any, Iterable

from gw2api.settings import Settings

from ..account import AccountState
from ..recipes import Disagreements, RecipeBook
from .curated import MysticCraftingData
from .currencies import CurrencyRates
from .drops import DropResearch
from .gw2app_data import Gw2AppData
from .loaders import MarketData, ReferenceData
from .pact import PactSupply
from .places import Places
from .research import ForgeResearch
from ..sources.wiki_promotions import by_output_name
from .salvage import SalvageResearch
from .valuation import Graph
from .vault import VaultSeason


def state_path(settings: Settings, *parts: str) -> Path:
    return Path(settings.storage.state_directory).joinpath(*parts)


def rates_path(settings: Settings) -> Path:
    return state_path(settings, "graph", "currency-rates.json")


def routes_path(settings: Settings) -> Path:
    return state_path(settings, "graph", "currency-routes.json")


def load_market(settings: Settings) -> MarketData:
    """The recorder's latest prices and order books, as every reader of them loads them.

    One place, because the window reads them again on their own when a newer
    sweep lands (step 6, block 6, section 1) and a second spelling of this would
    drift from the one the graph was built with.
    """
    from ..viewer import is_viewer, state_for_reading

    return MarketData.load(settings.storage.directory, state_path(settings, "market", "index"),
                           published_index_dir=state_for_reading(settings, "market", "index")
                           if is_viewer(settings) else None)


def build_graph(settings: Settings) -> Graph:
    reference = ReferenceData.load(settings.reference.directory)
    from ..viewer import is_viewer

    market = load_market(settings)
    # The newest reads this PC can see, its own or the archive's (block 53, section 3), and the units on their way to
    # the bank or storage (block 55, section 1): the one loader, account.AccountState.for_this_pc.
    account = AccountState.for_this_pc(settings)
    curated = MysticCraftingData.load(settings.reference.directory)
    places = Places.load(settings.reference.directory)
    promotions = by_output_name(settings.reference.directory)
    research = ForgeResearch.load(settings.reference.directory,
                                  {name: ids[0] for name, ids in reference._by_name.items() if len(ids) == 1})
    gw2app = Gw2AppData(settings.reference.directory, settings.storage.state_directory,
                        bundled=is_viewer(settings))
    drops = DropResearch.load(settings.reference.directory, reference.items, reference.currencies, gw2app=gw2app)
    salvage = SalvageResearch.load(settings.reference.directory, reference.items, reference.currencies)
    pact = PactSupply.load(settings.reference.directory)
    vault = VaultSeason.load(settings.reference.directory)
    rates = CurrencyRates.load(rates_path(settings))
    yours = RecipeBook.load(settings.storage.state_directory)
    disagreements = Disagreements.load(settings.storage.state_directory)
    graph = Graph(reference, market, account, curated=curated, places=places, research=research, promotions=promotions,
                  drops=drops, salvage=salvage, pact=pact, vault=vault, gw2app=gw2app, currency_rates=rates, yours=yours,
                  disagreements=disagreements, currency_overrides=settings.graph.currency_values,
                  journal=state_path(settings, "graph", "pays-for-itself.jsonl"))
    # The folder its reference data was read from, from the settings the program was given: whatever asks a graph
    # where its data lives (projects.plan._reference_folder) is answered from these settings and never looks for a
    # settings file of its own - a window given --config read his config.local.json from the default place for the
    # Item tab's Get more (block 40, section 1c; the check of f77132c, Finding 4).
    graph.reference_dir = str(settings.reference.directory)
    return graph


#: A currency whose spent prices moved is worked out again at most this often
#: behind the screen; asked for now (the Projects screen, a Get more walk) it is at
#: once (block 26, section 4; his "2 agreed" of 26 September).
WALK_AGAIN_SECONDS = 3600.0


def _current_rungs(graph: Graph, cid: int) -> list[list[int]]:
    """A currency's ladder as it stands now: the gem's from the exchange recorded last,
    the others' as this graph holds them."""
    from .currencies import GEM_ID, exchange_rate, rungs_of

    if int(cid) == GEM_ID:
        return rungs_of(exchange_rate(graph))
    rates = graph.currency_rates
    return rungs_of(rates.get(cid) if rates is not None else None)


def gem_moved(graph: Graph) -> bool:
    """Whether the recorded gem exchange gives the gem another ladder than the saved one
    (block 31, section 5): the saved rate stood at 11 September's exchange for two weeks,
    because nothing a sweep changes is a price it spends."""
    from .currencies import GEM_ID, exchange_rate, rungs_of

    if graph.market.exchange is None:
        return False
    rates = graph.currency_rates
    saved = rates.get(GEM_ID) if rates is not None else None
    now = exchange_rate(graph)
    return saved is None or rungs_of(saved) != rungs_of(now) or saved.priced_from != now.priced_from


def rates_moved(rate: Any, graph: Graph) -> bool:
    """Whether a currency this rate is priced through - gems, Karma, Badges of Honor -
    stands at another ladder now than when this one was worked out (block 31, 5)."""
    kept = getattr(rate, "spent_rates", None)
    if not kept:
        return False
    return any(_current_rungs(graph, cid) != [list(r) for r in rungs] for cid, rungs in kept.items())


def reference_moved(rate: Any, graph: Graph) -> bool:
    """Whether the game data this rate's routes were found from has changed since (a game
    update): a rate that read no price and no book rests on that data alone."""
    from .currencies import fingerprint_key, reference_fingerprint

    kept = getattr(rate, "spent_reference", "")
    if not kept:
        return False
    try:
        return fingerprint_key(reference_fingerprint(graph)) != kept
    except Exception:  # noqa: BLE001 - a graph with part of its data: nothing to compare
        return False


def books_moved(rate: Any, graph: Graph) -> bool:
    """Whether a newer sweep of an order book this rate's routes walked has landed since
    it was worked out (block 31, section 5): a value routes a book as well as a price, so
    a new book can move it too.  Never recorded (a figure from before this): unknown,
    and counted as moved, as a price never kept is."""
    kept = getattr(rate, "spent_books", None)
    if kept is None:
        return True
    if not any((graph.market.depth_at(kind) or stamp) != stamp for kind, stamp in kept.items()):
        return False
    # A newer sweep landed: it moves the rate only when a book its walk read has changed (block 34, section
    # 10e; the check of 687be43, Finding 11: 30 of 38 walked rates walk the watch-list books swept every 5
    # minutes, and a Projects open walked Badge of Honor again to the very same value).
    marks = getattr(rate, "spent_book_marks", None)
    if marks is None:
        return True                                  # a figure from before the marks: its sweeps' times decide
    from .loaders import book_mark

    held = graph.market.peek_books(int(item) for item in marks)
    return any(book_mark(held.get(int(item))) != mark for item, mark in marks.items())


def rests_on(rate: Any, graph: Graph, fallback: str = "", *, _seen: frozenset = frozenset()) -> str:
    """When the newest price or exchange rate this rate rests on was taken - the honest
    age of its figure (block 31, section 5; THE list item 171).

    A rate kept its first stamp for as long as nothing it spent moved: a plan paying in
    Badges of Honor said its prices were 12.2 days old while every price under it had
    been read again, unchanged, five minutes before.  Now:
    - gold and a figure from his settings rest on no price: they are as fresh as the
      prices in hand;
    - the gem rests on the gem exchange: the time of the recording it was worked out
      from;
    - a derived rate whose spent prices, the order-book sweeps it walked and the
      currencies it is priced through all stand as they did rests on the newest prices
      sweep, which read them again, and on those book sweeps - the older of the two; one
      whose did not is as old as its own stamp, until it is worked out again;
    - a rate whose walk read no price and no book (its routes read only the game's own
      data) rests on that data, and is as fresh as the prices in hand.
    """
    from .currencies import GEM_ID
    from .loaders import prices_moved

    prices_at = graph.market.prices_at or ""
    own = str(getattr(rate, "priced_from", "") or fallback or "")
    # The newer of its own stamp and the newest prices the pass behind the screen checked it against and found it
    # unmoved (block 53, section 1(a)): a figure that still agrees with those prices is as old as they are.
    checked = str(getattr(rate, "checked_against", "") or "")
    if checked and checked > own:
        own = checked
    source = getattr(rate, "source", "")
    if source in ("coin", "override"):
        return prices_at or own
    if getattr(rate, "currency_id", None) == GEM_ID or source != "derived":
        return own                                  # the gem: the recording it was worked out from
    spent = getattr(rate, "spent_prices", None)
    if (spent is None or rates_moved(rate, graph) or books_moved(rate, graph) or reference_moved(rate, graph)
            or prices_moved(spent, graph.market.prices)):
        return own
    newest = max(prices_at, own) if prices_at else own
    marked = getattr(rate, "spent_book_marks", None) is not None
    for kind, stamp in (getattr(rate, "spent_books", None) or {}).items():
        # The book sweeps it walked, still the newest - or, with every walked book's content as it was, the
        # newer sweep that read them again (block 34, section 10e).
        current = (graph.market.depth_at(kind) or stamp) if marked else stamp
        if current and current < newest:
            newest = current
    # ...and never fresher than a currency it is priced through (a loop is never followed).
    rates = graph.currency_rates
    seen = _seen | {getattr(rate, "currency_id", None)}
    for cid in (getattr(rate, "spent_rates", None) or {}):
        under = rates.get(cid) if rates is not None else None
        if under is None or cid in seen:
            continue
        theirs = rests_on(under, graph, fallback, _seen=seen)
        if theirs and theirs < newest:
            newest = theirs
    return newest


def follow_the_exchange(settings: Settings, graph: Graph, *, save: bool = True) -> Any:
    """The gem rate worked out again from the exchange the recorder recorded last, when it
    moved (block 31, section 5); written to the rates file with the rest as they are.
    Returns the new gem rate, or None when it had not moved."""
    from .currencies import GEM_ID, exchange_rate

    if not gem_moved(graph):
        return None
    rates = graph.currency_rates if graph.currency_rates is not None else CurrencyRates()
    rate = exchange_rate(graph)
    rate.worked_at = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
    rates.rates[GEM_ID] = rate
    graph.currency_rates = rates
    if save:
        rates.save(rates_path(settings))
    return rate


def stale_currencies(graph: Graph, wanted: Iterable[int] | None = None, *, now_asked: bool = False,
                     now: _dt.datetime | None = None) -> set[int]:
    """Which of ``wanted`` must be worked out again against the prices this graph holds.

    Stale means MOVED (block 26, section 4): a currency with no figure; or one worked
    out from an older sweep where a price its value routes actually spent differs now
    (a compare per item, no walk) - and, behind the screen, only when its last walk was
    an hour ago or more.  ``now_asked`` (he opened the Projects screen; a Get more walk)
    drops the hour.  Any new sweep used to make every currency stale: the walk ran after
    every prices sweep, 29 to 46 s of the window's processor, twelve times an hour.
    Asked per currency rather than per file: a route walk prices only the currencies it
    pays in.  With no ``wanted`` the question is asked of every currency with a rate.
    """
    from .currencies import GEM_ID

    rates = graph.currency_rates
    prices_at = graph.market.prices_at
    if wanted is not None and not wanted:
        return set()
    if rates is None or not prices_at:
        return set(int(c) for c in wanted) if wanted is not None else set()
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    asking = set(int(c) for c in wanted) if wanted is not None else set(rates.rates)
    stale: set[int] = set()
    for cid in asking:
        rate = rates.rates.get(cid)
        if rate is None:
            stale.add(cid)
            continue
        if rate.source in ("coin", "override"):
            continue                                 # they rest on no price: gold, his settings
        if cid == GEM_ID:
            # The gem follows the recorded exchange, at once - it is no walk (block 31, 5).
            if gem_moved(graph):
                stale.add(cid)
            continue
        if rates_moved(rate, graph):
            stale.add(cid)                           # a currency it is priced through moved
            continue
        # A price it spent, a book sweep it walked or the game data its routes came from
        # (block 31, section 5), newer now.
        if _unmoved(rate, graph, prices_at, rates_checked=True):
            continue
        if not now_asked:
            try:
                walked = _dt.datetime.fromisoformat(rate.worked_at) if rate.worked_at else None
            except ValueError:
                walked = None
            if walked is not None and (now - walked).total_seconds() < WALK_AGAIN_SECONDS:
                continue
        stale.add(cid)
    return stale


def _unmoved(rate: Any, graph: Graph, prices_at: str, *, rates_checked: bool = False) -> bool:
    """Whether a walked rate stands against the prices in hand: no book sweep it walked and no game data its routes
    came from is newer, and no price it spent moved (or it was worked out from these very prices) - the test the pass
    behind the screen skips a rate by (block 26, section 4; block 31, section 5).  ``rates_checked``: the currencies
    it is priced through were already asked about (``stale_currencies`` asks them first)."""
    from .loaders import prices_moved

    if not rates_checked and rates_moved(rate, graph):
        return False
    if books_moved(rate, graph) or reference_moved(rate, graph):
        return False
    return rate.priced_from == prices_at or not prices_moved(rate.spent_prices, graph.market.prices)


def note_the_checked(graph: Graph, wanted: Iterable[int]) -> set[int]:
    """The rates of ``wanted`` the pass behind the screen checks against the prices in hand and finds unmoved, each
    given those prices' time as ``checked_against`` (block 53, section 1(a)).

    The pass skipped such a rate without writing down that it had been looked at, so a rate still right kept its
    first stamp: the phone said "prices from 00:25, 26.6 days ago" of 11 September while every price under the plan
    had been read again minutes before - the window hid it by working every rate out again when the Projects screen
    opened.  Gold, a figure from his settings and the gem are not walked (they rest on what they rest on); a rate
    with no figure, or one already stamped with these prices, is left as it is.  Returns the ids it stamped: the
    caller saves the file when there are any.  No walk, no price looked up beyond the compare."""
    from .currencies import GEM_ID

    rates = graph.currency_rates
    prices_at = graph.market.prices_at or ""
    if rates is None or not prices_at:
        return set()
    stamped: set[int] = set()
    for cid in set(int(c) for c in wanted):
        rate = rates.rates.get(cid)
        if rate is None or not rate.known or rate.source != "derived" or cid == GEM_ID:
            continue
        if rate.checked_against and rate.checked_against >= prices_at:
            continue
        if not _unmoved(rate, graph, prices_at):
            continue
        rate.checked_against = prices_at
        stamped.add(cid)
    return stamped


def rates_are_current(settings: Settings, graph: Graph, *, now_asked: bool = False) -> bool:
    """Does every saved rate stand against the prices this graph is holding (no price
    it spends moved, or - behind the screen - not within the hour; block 26, 4)?"""
    rates = graph.currency_rates
    return bool(rates is not None and rates.rates and graph.market.prices_at
                and not stale_currencies(graph, now_asked=now_asked))


# ------------------------------------------------ the currency routes (1c) --
#
# Searching every currency's routes is the slow part of pricing a wallet: about
# 135 of the commit check's 165 to 181 seconds in block 12, and the same wait at
# every window start, because his saved routes were of 15 September and nothing
# that ran on his real settings had saved them since.  So they have ONE owner:
# the refresh job on the recording PC, which searches them once per change of the
# reference, in a process of its own, and saves them (work_out_and_save_routes,
# run as "python -m compass currency-routes").  Everybody else reads what it
# saved - and where that is missing or stale, works them out in memory and keeps
# them for the life of the process, never on disk (block 13, section 1c).

#: The routes this process had to work out itself, by fingerprint: one entry.
_WORKED_OUT_HERE: dict[str, Any] = {}
#: The last thing said in the log about them, so it is said once, not per price.
_SAID: dict[str, Any] = {}

#: What each way of getting the routes is called.
SAVED, IN_MEMORY, WORKED_OUT = "saved", "worked out earlier in this process", "worked out"


def fingerprint_on_disk(settings: Settings) -> dict[str, Any]:
    """The reference fingerprint read from the files, without building a graph.

    The same pieces a graph is built from, put through the same arithmetic
    (currencies.fingerprint_of), so the refresh job's cheap question gets the
    answer a window's graph would give.
    """
    from .curated import curated_version
    from .currencies import fingerprint_of
    from .loaders import manifest_versions, newest_game_build

    return fingerprint_of(newest_game_build(settings.storage.directory),
                          manifest_versions(settings.reference.directory),
                          curated_version(settings.reference.directory),
                          PactSupply.load(settings.reference.directory))


def routes_due(settings: Settings) -> tuple[bool, dict[str, Any], Any]:
    """Whether the saved routes rest on a reference that has since changed.

    (due, the fingerprint now, the saved routes or None).
    """
    from .currencies import CurrencyRoutes

    now = fingerprint_on_disk(settings)
    saved = CurrencyRoutes.load(routes_path(settings))
    return (saved is None or saved.fingerprint != now), now, saved


def routes_for(settings: Settings, graph: Graph, *, between: Any = None,
               log: Any = None) -> tuple[Any, str]:
    """The currency routes for this graph's reference, and how they were had.

    The saved routes when they rest on this very reference; else the ones this
    process already worked out for it; else a search, kept in memory only.
    """
    import time

    from .currencies import CurrencyRoutes, find_routes, fingerprint_key, reference_fingerprint

    wanted = reference_fingerprint(graph)
    saved = CurrencyRoutes.load(routes_path(settings))
    if saved is not None and saved.fingerprint == wanted:
        how, routes = SAVED, saved
    else:
        key = fingerprint_key(wanted)
        routes = _WORKED_OUT_HERE.get(key)
        how = IN_MEMORY
        if routes is None:
            started = time.monotonic()
            routes = find_routes(graph, between=between)
            routes.seconds = time.monotonic() - started
            _WORKED_OUT_HERE.clear()
            _WORKED_OUT_HERE[key] = routes
            how = WORKED_OUT
    _say_routes(log, how, routes, settings)
    return routes, how


def _say_routes(log: Any, how: str, routes: Any, settings: Settings) -> None:
    """One line in the log, once per way: which routes a price rests on."""
    said = (how, routes.found_at)
    if _SAID.get("last") == said:
        return
    _SAID["last"] = said
    if log is None:
        from gw2api.observability import get_logger

        log = get_logger("compass")
    if how == SAVED:
        log.info("currency routes reused from %s (worked out %s)", routes_path(settings),
                 routes.found_at[:16].replace("T", " "))
    elif how == WORKED_OUT:
        log.info("currency routes worked out in memory in %.0f s: the saved ones were missing or rest on "
                 "an older reference, and only the refresh job saves them", routes.seconds)


def work_out_and_save_routes(settings: Settings, *, force: bool = False) -> dict[str, Any]:
    """The owner's step: search the routes once and save them, when they are due.

    Run by the refresh job as a process of its own, which ends - the job's
    memory stays flat, and nothing builds a graph inside a long-running program
    (the recorder's stop of 10 September).  Returns what it did, for the job's
    log and health row.
    """
    import datetime as _dt
    import time

    from .currencies import CurrencyRoutes, find_routes, reference_fingerprint

    started = time.monotonic()
    graph = build_graph(settings)
    wanted = reference_fingerprint(graph)
    saved = CurrencyRoutes.load(routes_path(settings))
    if saved is not None and saved.fingerprint == wanted and not force:
        return {"state": "current", "worked_out_at": saved.found_at, "seconds": round(saved.seconds, 1),
                "loading": round(time.monotonic() - started, 1)}
    loaded = time.monotonic()
    routes = find_routes(graph)
    routes.seconds = time.monotonic() - loaded
    routes.save(routes_path(settings))
    return {"state": "worked out", "worked_out_at": routes.found_at, "seconds": round(routes.seconds, 1),
            "loading": round(loaded - started, 1),
            "at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()}


def stamp_rates(rates: CurrencyRates, graph: Graph, worked: str | None = None) -> CurrencyRates:
    """Each rate stamped with what it rests on (block 31, section 5): the gem with the exchange recording it
    came from, every other with the prices in hand - and never fresher than the order-book sweeps its walk
    read - and when it was worked out.  The one stamping, for the windows and the typed command alike (block
    34, section 10f: the command stamped every rate, the gem included, with the prices' time)."""
    from .currencies import GEM_ID

    stamp = graph.market.prices_at or ""
    worked = worked or _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
    for rate in rates.rates.values():
        if not (rate.currency_id == GEM_ID and rate.priced_from):
            rate.priced_from = min([stamp] + [s for s in (rate.spent_books or {}).values() if s]) if stamp else stamp
        rate.worked_at = worked
    return rates


def ensure_rates(settings: Settings, graph: Graph, *, only: Iterable[int] | None = None,
                 force: bool = False, save: bool = True,
                 between: Any = None, now_asked: bool = True) -> tuple[CurrencyRates, bool]:
    """What the wallet currencies are worth, worked out from the prices this graph
    already holds.

    On demand, never on a timer.  Each figure is kept until a newer prices snapshot
    lands, and written to the rates file so every reader - this window, the typed
    commands, the scanner later - sees the same figure, with its age.  The route
    search itself is redone only when the reference data changed.

    ``only`` prices just those currencies and whatever their routes spend, merging
    them into what is already saved.  That is what a route walk asks for: pricing
    all of them walks a value route for each and costs a couple of minutes, while a
    road usually pays in one or two, or none.  Without it every currency is priced,
    which is what the typed command does when run by hand.

    ``save`` off works the figures out into this graph and writes nothing at
    all.  That is for a reader who is only asking - the golden questions - and
    must not leave a mark on the owner's store for having asked.

    Returns the rates and whether anything was worked out afresh.
    """
    from .currencies import GEM_ID, price_routes

    wanted = None if only is None else set(int(c) for c in only)
    if not force:
        if wanted is None and rates_are_current(settings, graph, now_asked=now_asked):
            return graph.currency_rates, False           # type: ignore[return-value]
        if wanted is not None and not stale_currencies(graph, wanted, now_asked=now_asked):
            return graph.currency_rates or CurrencyRates(), False
    # The routes are read, never written here: the refresh job on the recording
    # PC is their one owner (block 13, section 1c).  Missing or stale, they are
    # worked out in memory, once per process and per change of the reference.
    routes, _ = routes_for(settings, graph, between=between)
    priced = price_routes(graph, routes, only=wanted, between=between)
    stamp = graph.market.prices_at or ""
    stamp_rates(priced, graph)
    merged = graph.currency_rates if (wanted is not None and graph.currency_rates is not None) else CurrencyRates()
    merged.rates.update(priced.rates)
    merged.computed_at = priced.computed_at
    if wanted is None:
        merged.priced_from = stamp
        merged.notes = priced.notes
    if save:
        merged.save(rates_path(settings))
    graph.currency_rates = merged
    return merged, True


#: What a money line says while a currency the plan pays in has no rate yet.
#: Never a blank, and never nought: nought is a price and this is an absence.
BEING_WORKED_OUT = "currency values being worked out"


def currencies_a_plan_pays_in(plans: Iterable[Any], graph: Graph) -> set[int]:
    """Which wallet currencies these plans' routes actually pay in.

    A currency step becomes a line of its own, carrying the currency's own name,
    and a vendor way in a line's fold names the currency it charges.  Both are
    turned back into ids off the reference list, so a leg that is not a wallet
    currency at all - a salvage kit's charges, already priced in gold - matches
    nothing and is skipped.  Coin and gems are left out: coin is gold, and the
    gem rate comes from the exchange, so neither is ever worked out from a route.

    This is the plan's half of what ``currencies_paid_in`` does for a Get more
    walk, and it exists for the same reason: pricing all seventy-nine costs a
    couple of minutes, and a plan usually pays in one or two, or none.
    """
    from .currencies import COIN_ID, GEM_ID

    by_name = {str(name).lower(): int(cid)
               for cid, name in (graph.reference.currencies or {}).items()
               if int(cid) not in (COIN_ID, GEM_ID)}
    found: set[int] = set()
    for plan in plans:
        for line in getattr(plan, "lines", ()) or ():
            if getattr(line, "source", "") == "currency" or getattr(line, "kind", "") == "currency":
                cid = by_name.get(str(getattr(line, "step", "")).lower())
                if cid is not None:
                    found.add(cid)
            for way in getattr(line, "ways", ()) or ():
                cid = by_name.get(str((way or {}).get("currency") or "").lower())
                if cid is not None:
                    found.add(cid)
    return found


def price_what_the_plans_spend(settings: Settings, graph: Graph, plans: Iterable[Any],
                               *, save: bool = True, between: Any = None,
                               kept: Iterable[int] = (), now_asked: bool = True) -> tuple[set[int], bool]:
    """Work out what these plans pay in, where the saved figure is older than the
    prices in hand.

    The same path a Get more walk takes, asked by whoever built a plan: the rates
    file is made when it is missing and a currency is re-priced when a newer
    prices snapshot has landed.  On demand, never on a timer, kept until the next
    snapshot.

    Returns the currencies it worked on and whether anything was worked out
    afresh, so the caller can decide whether the plan is worth rebuilding.  A
    failure here is never raised: the last saved figure with its age beats no
    answer at all, and no screen waits on this.

    ``save`` off keeps the figures in this graph and writes nothing: asking a
    question about the owner's data must not change the owner's data.

    ``kept`` names currencies whose rate in this graph is taken as it stands,
    however old its prices: only the commit check asks it, for the rates it
    priced a few commits ago (tools/plan_check.py; block 14, section 1a).  A
    window, a typed command and ``check`` never pass it.  A kept currency with no
    rate at all is still worked out.
    """
    rates = graph.currency_rates
    first_run = rates is None or not rates.rates
    wanted = currencies_a_plan_pays_in(plans, graph)
    stale = stale_currencies(graph, wanted, now_asked=now_asked)
    if kept and not first_run:
        stale = {cid for cid in stale if not (int(cid) in set(int(c) for c in kept) and rates.get(cid) is not None)}
    if not first_run and not stale:
        return set(), False
    try:
        # The very first time, when there is no rates file at all, every currency
        # is worked out - the same thing the typed command does by hand.  The
        # cost model weighs routes against currency values it never ends up
        # spending, so a plan built with only its own currencies priced chooses
        # a different route from one built on a full file, and two machines
        # would disagree about the same project.  After that first minute it is
        # only ever the ones this plan pays in, and only the stale ones.
        _, worked_out = ensure_rates(settings, graph, only=None if first_run else stale,
                                     save=save, between=between, now_asked=True)
    except Exception:                    # noqa: BLE001 - an old rate with its age beats none
        return stale, False
    return (set(graph.currency_rates.rates) if first_run else stale), worked_out


def prices_behind_the_rates(graph: Graph, wanted: Iterable[int] | None = None) -> str:
    """When the prices behind these rates were taken, oldest first.

    The money on a plan is gold prices and currency rates together, and the rates
    rest on a prices snapshot of their own.  The oldest of the two is the honest
    age to show, because that is the oldest thing the figure depends on.
    """
    rates = graph.currency_rates
    stamps = [graph.market.prices_at or ""]
    if rates is not None and rates.rates:
        asking = set(int(c) for c in wanted) if wanted is not None else set(rates.rates)
        for cid in asking:
            rate = rates.rates.get(cid)
            # What each rests on (block 31, section 5): a rate whose prices the newest
            # sweep read again unchanged is as fresh as that sweep, not as its first
            # pricing - "prices from 14:49, 12.2 days ago" was that.  A currency with
            # no figure carries no price into a plan.
            if rate is not None and rate.known:
                stamps.append(rests_on(rate, graph, rates.priced_from))
    real = [s for s in stamps if s]
    return min(real) if real else ""


__all__ = ["build_graph", "load_market", "ensure_rates", "rates_are_current", "stale_currencies", "rates_path", "routes_path",
           "fingerprint_on_disk", "routes_due", "routes_for", "work_out_and_save_routes",
           "state_path", "currencies_a_plan_pays_in", "price_what_the_plans_spend",
           "prices_behind_the_rates", "note_the_checked", "BEING_WORKED_OUT", "WALK_AGAIN_SECONDS"]
