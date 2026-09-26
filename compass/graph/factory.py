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
    account = AccountState.load(settings.storage.directory)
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
    return Graph(reference, market, account, curated=curated, places=places, research=research, promotions=promotions, drops=drops,
                 salvage=salvage, pact=pact, vault=vault, gw2app=gw2app, currency_rates=rates, yours=yours, disagreements=disagreements,
                 currency_overrides=settings.graph.currency_values,
                 journal=state_path(settings, "graph", "pays-for-itself.jsonl"))


#: A currency whose spent prices moved is worked out again at most this often
#: behind the screen; asked for now (the Projects screen, a Get more walk) it is at
#: once (block 26, section 4; his "2 agreed" of 26 September).
WALK_AGAIN_SECONDS = 3600.0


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
    from .loaders import prices_moved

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
        if rate.priced_from == prices_at or not prices_moved(rate.spent_prices, graph.market.prices):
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
    from .currencies import price_routes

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
    worked = _dt.datetime.now(tz=_dt.timezone.utc).isoformat()
    for rate in priced.rates.values():
        rate.priced_from = stamp
        rate.worked_at = worked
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
            if rate is not None:
                stamps.append(rate.priced_from or rates.priced_from or "")
    real = [s for s in stamps if s]
    return min(real) if real else ""


__all__ = ["build_graph", "load_market", "ensure_rates", "rates_are_current", "stale_currencies", "rates_path", "routes_path",
           "fingerprint_on_disk", "routes_due", "routes_for", "work_out_and_save_routes",
           "state_path", "currencies_a_plan_pays_in", "price_what_the_plans_spend",
           "prices_behind_the_rates", "BEING_WORKED_OUT", "WALK_AGAIN_SECONDS"]
