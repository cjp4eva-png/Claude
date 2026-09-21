"""The pre-commit plan check, in one process.

The hook used to start a fresh Python four times - ``projects plan`` once per
project, ``projects do-next`` once, ``python -m unittest tests.test_plan_truths``
once - and each of the four loaded the whole world and worked every plan out
again.  Measured on 3a1050f with his two projects: 392 s, of which 173 s was
the first plan (the currency rates priced on the way), 96 s the second, 43 s Do
next and 77 s the truths.  A slow guard gets bypassed: block 10's ten commits
all skipped it.

Here the world is loaded once, every plan is built once, each of his plans is
printed from that one build, Do next is printed from the same built plans, and
the truths of tests/test_plan_truths.py are run against those same plans.
Nothing the hook guarded is let go: it still runs from a clean checkout of what
is being committed, on the scratch settings the hook wrote, and it still
refuses the commit when a plan cannot print, when Do next cannot print, or when
a truth fails - with the same lines it always printed.

What it worked out that costs minutes is kept between commits under the
temporary folder, never in his store: the currency routes (block 13), and the
rates it priced for the currencies his plans pay in, reused for six hours on
routes of the same fingerprint (block 14, section 1a) - one line says so when
they are.  A window, a typed command and ``check`` never see either cache.

    python tools/plan_check.py <scratch settings> <folder for the printed plans>

It answers 0, or prints REFUSED and answers 1.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import traceback
from pathlib import Path

#: The prefix every line of the hook carries, so a person can tell its lines
#: from git's.
SAYS = "pre-commit:"

#: Where the check keeps the currency routes it worked out, between commits: in
#: the temporary folder, by the fingerprint of the reference they rest on - never
#: in his store (block 13, section 1c).  The search was about 135 of the hook's
#: 165 to 181 seconds in block 12, paid again on every commit.
CACHE_DIRNAME = "compass-plan-check-routes"
#: How many fingerprints are kept; older ones go.
CACHE_KEPT = 3
#: How long the check reuses the currency rates it priced itself, kept beside
#: the routes (block 14, section 1a).  Pricing the currencies his plans pay in
#: was about 45 s of the warm check, and a rate goes stale with every prices
#: snapshot - his recorder lands one every five minutes - so a cache keyed by
#: the snapshot would almost never hit.  The check guards the truths of the
#: plans, not the freshness of a rate: rates it priced within these hours, on
#: routes of the same fingerprint, are taken as they stand, and it says so.
RATES_KEPT_HOURS = 6


def cache_folder() -> Path:
    import tempfile

    return Path(tempfile.gettempdir()) / CACHE_DIRNAME


def routes_from_the_cache(world, folder: Path | None = None) -> str:  # noqa: ANN001 - the CLI's world
    """Put the cached routes for this reference into the scratch state, when the
    copied ones rest on another.  Returns what happened, for the timing line.

    A courtesy that saves minutes, never a reason to refuse a commit: anything
    that goes wrong here leaves the check to work the routes out itself.
    """
    try:
        return _routes_from_the_cache(world, folder)
    except Exception:                                # noqa: BLE001 - see above
        return ""


def _routes_from_the_cache(world, folder: Path | None) -> str:  # noqa: ANN001
    import shutil

    from compass.graph.currencies import CurrencyRoutes, fingerprint_key, reference_fingerprint
    from compass.graph.factory import routes_path

    wanted = reference_fingerprint(world.graph)
    target = routes_path(world.settings)
    saved = CurrencyRoutes.load(target)
    if saved is not None and saved.fingerprint == wanted:
        return "currency routes from the copied state"
    cached = (folder or cache_folder()) / f"currency-routes-{fingerprint_key(wanted)}.json"
    found = CurrencyRoutes.load(cached)
    if found is None or found.fingerprint != wanted:
        return ""
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(cached, target)
    return "currency routes from the check's own cache"


def routes_into_the_cache(folder: Path | None = None) -> str:
    """Keep the routes this process had to work out, for the next commit."""
    try:
        return _routes_into_the_cache(folder)
    except Exception:                                # noqa: BLE001 - a courtesy, as above
        return ""


def _routes_into_the_cache(folder: Path | None) -> str:
    from compass.graph import factory
    from compass.graph.currencies import fingerprint_key

    kept = list(factory._WORKED_OUT_HERE.values())  # noqa: SLF001 - this process's own memory
    if not kept:
        return ""
    routes = kept[-1]
    where = folder or cache_folder()
    where.mkdir(parents=True, exist_ok=True)
    routes.save(where / f"currency-routes-{fingerprint_key(routes.fingerprint)}.json")
    older = sorted(where.glob("currency-routes-*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    for stale in older[CACHE_KEPT:]:
        try:
            stale.unlink()
        except OSError:
            pass
    return f"currency routes worked out in {routes.seconds:.0f} s and kept for the next commit"


def _rates_file(world, folder: Path | None) -> Path:  # noqa: ANN001 - the CLI's world
    from compass.graph.currencies import fingerprint_key, reference_fingerprint

    return (folder or cache_folder()) / f"currency-rates-{fingerprint_key(reference_fingerprint(world.graph))}.json"


def _clock(stamp: str) -> str:
    """"10:12" on this PC's clock, from a stamp with its zone."""
    import datetime as _dt

    try:
        when = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return str(stamp)
    if when.tzinfo is None:
        when = when.replace(tzinfo=_dt.timezone.utc)
    return when.astimezone().strftime("%H:%M")


def rates_from_the_cache(world, folder: Path | None = None,  # noqa: ANN001 - the CLI's world
                         now=None) -> tuple[set[int], str]:    # noqa: ANN001 - a datetime, for the tests
    """Put the rates an earlier check priced into this world's graph, when they
    rest on routes of the same fingerprint and are younger than
    ``RATES_KEPT_HOURS``.  Returns the currencies to take as they stand, and the
    line to print ("" when nothing was reused).

    A courtesy, like the routes: anything that goes wrong leaves the check to
    price them itself.
    """
    try:
        return _rates_from_the_cache(world, folder, now)
    except Exception:                                # noqa: BLE001 - see above
        return set(), ""


def _rates_from_the_cache(world, folder: Path | None, now) -> tuple[set[int], str]:  # noqa: ANN001
    import datetime as _dt

    from compass.graph.currencies import CurrencyRates

    path = _rates_file(world, folder)
    if not path.is_file():
        return set(), ""
    raw = json.loads(path.read_text(encoding="utf-8"))
    priced_at = _dt.datetime.fromisoformat(str(raw["priced_at"]))
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    if not (_dt.timedelta(0) <= now - priced_at < _dt.timedelta(hours=RATES_KEPT_HOURS)):
        return set(), ""
    rates = CurrencyRates.from_dict(raw["rates"])
    kept = {int(c) for c in raw.get("currencies") or () if rates.get(int(c)) is not None}
    if not kept:
        return set(), ""
    world.graph.currency_rates = rates
    return kept, (f"currency rates reused from {_clock(raw['priced_at'])}, "
                  f"priced from the {_clock(raw.get('priced_from') or '')} prices")


def rates_into_the_cache(world, plans, reused: set[int],  # noqa: ANN001 - the CLI's world and plans
                         folder: Path | None = None) -> str:
    """Keep the rates this check priced, for the next commits.

    Only after a check that priced them all itself (nothing reused): one that
    took them from the cache leaves the file as it was, so its age stays the age
    of its oldest figure.
    """
    try:
        return _rates_into_the_cache(world, plans, reused, folder)
    except Exception:                                # noqa: BLE001 - a courtesy, as above
        return ""


def _rates_into_the_cache(world, plans, reused: set[int], folder: Path | None) -> str:  # noqa: ANN001
    import datetime as _dt

    from compass.graph.factory import currencies_a_plan_pays_in

    if reused:
        return ""
    graph = world.graph
    rates, stamp = graph.currency_rates, graph.market.prices_at or ""
    if rates is None or not stamp:
        return ""
    priced = sorted(cid for cid in currencies_a_plan_pays_in(plans.values(), graph)
                    if rates.get(cid) is not None and rates.get(cid).priced_from == stamp)
    if not priced:
        return ""
    path = _rates_file(world, folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"priced_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(), "priced_from": stamp,
               "currencies": priced, "rates": rates.to_dict()}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(path)
    older = sorted(path.parent.glob("currency-rates-*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    for stale in older[CACHE_KEPT:]:
        try:
            stale.unlink()
        except OSError:
            pass
    return f"currency rates for {len(priced)} currencies kept for the next commits"


def his_goals(config: str) -> list[str]:
    """The projects he actually has, read before anything is built.

    Not three names typed into the hook: Aurora, Conflux and Coalescence were
    his on 15 September, by 20 September it was Obsidian Light Pants and
    Conflux, and a guard that stops working when he changes his mind is not a
    guard.  A project that is already done is not planned.
    """
    raw = json.loads(Path(config).read_text(encoding="utf-8"))
    where = Path(raw["storage"]["state_directory"]) / "projects" / "projects.json"
    try:
        mine = json.loads(where.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        mine = {}
    return [str(one.get("name") or "") for one in (mine.get("projects") or ())
            if not one.get("done_at") and one.get("name")]


def refuse(why: str, said: str = "", lines: int = 25) -> int:
    print()
    print(f"{SAYS} REFUSED - {why}")
    tail = [line for line in said.splitlines()][-lines:]
    for line in tail:
        print(line)
    return 1


def run(config: str, out: Path) -> int:
    started = time.perf_counter()
    times: dict[str, float] = {}
    out.mkdir(parents=True, exist_ok=True)
    goals = his_goals(config)
    if not goals:
        print(f"{SAYS} no projects on the list, so no plan to run.  Carrying on.")

    # The world, loaded once, and every plan built once from it.  A crash here is
    # what a plan that cannot print looks like, so it refuses in the words the
    # first plan's check always used.
    try:
        from compass.cli import _project_world

        world = _project_world(argparse.Namespace(config=config))
        times["loading"] = time.perf_counter() - started
        # What was just loaded lives until this process ends, a few seconds after
        # the truths: frozen, Python's collector stops walking all of it again
        # every time the plans below make something new.  Measured on 20
        # September, the collector took 28 s of a real-plan build that way.
        import gc

        gc.freeze()
        routes = routes_from_the_cache(world)
        reused, rates_said = rates_from_the_cache(world)
        at = time.perf_counter()
        plans, reservations = world.plans(rates_kept=reused)
        times["the plans"] = time.perf_counter() - at
        routes = routes_into_the_cache() or routes
        routes = "; ".join(said for said in (routes, rates_into_the_cache(world, plans, reused)) if said)
    except Exception:                                # noqa: BLE001 - said, then refused
        first = goals[0] if goals else "the plans"
        return refuse(f"'projects plan {first}' failed on what you are committing.",
                      traceback.format_exc())

    if rates_said:
        print(f"{SAYS} {rates_said}.")
    at = time.perf_counter()
    from compass.screens.projects import print_plan

    for number, goal in enumerate(goals, start=1):
        project = world.store.get(goal)
        if project is None:
            names = ", ".join(p.name for p in world.store) or "none yet"
            return refuse(f"'projects plan {goal}' failed on what you are committing.",
                          f"There is no project called \"{goal}\".  You have: {names}")
        plan = plans.get(project.name)
        if plan is None:
            return refuse(f"'projects plan {goal}' failed on what you are committing.",
                          f"{project.name} could not be planned.")
        try:
            text = print_plan(plan)
        except Exception:                            # noqa: BLE001
            return refuse(f"'projects plan {goal}' failed on what you are committing.",
                          traceback.format_exc())
        (out / f"plan-{number}.txt").write_text(text + "\n", encoding="utf-8")
        if f"The plan for {goal}" not in text:
            return refuse(f"'{goal}' ran but printed no plan.", text)
        print(f"{SAYS} {goal} still prints.")

    # The Command Center's own panel, from the same built plans.  The two screens
    # share the plan's words, and the one time only one of them was re-read after
    # those words changed, "Earn 3 Gift of Battle" became "Earn not priced: it is
    # earned, not bought" and every test still passed.
    from compass.screens.command import print_do_next

    try:
        panel = print_do_next(world.store, plans, world.graph.account)
    except Exception:                                # noqa: BLE001
        return refuse("the Command Center's Do next panel failed on what you are committing.",
                      traceback.format_exc())
    (out / "do-next.txt").write_text(panel + "\n", encoding="utf-8")
    if not any(line.startswith("Do next: ") for line in panel.splitlines()):
        return refuse("Do next ran but printed no panel.", panel)
    print(f"{SAYS} the Command Center's Do next, from the same checkout:")
    for line in panel.splitlines():
        print(f"{SAYS}   {line}")
    times["printing"] = time.perf_counter() - at

    # And the truths, against those very plans - not a second world built for
    # them.  Printing is the floor; this is the list of things every line has to
    # be true about.  The tests package is imported only now: it points the
    # temporary folder and the path guard at a folder of its own, and the world
    # above had to be read from his reference first.
    at = time.perf_counter()
    import unittest

    import tests.test_plan_truths as truths

    truths.ALREADY_BUILT = (plans, reservations, world)
    heard = io.StringIO()
    try:
        result = unittest.TextTestRunner(stream=heard, verbosity=1).run(
            unittest.defaultTestLoader.loadTestsFromModule(truths))
    finally:
        truths.ALREADY_BUILT = None
    (out / "truths.txt").write_text(heard.getvalue(), encoding="utf-8")
    times["the truths"] = time.perf_counter() - at
    if not result.wasSuccessful() or not result.testsRun:
        return refuse("a plan broke one of the truths it has to satisfy.", heard.getvalue(), 30)
    print(f"{SAYS} the plans satisfy every truth.")
    print(f"{SAYS} done in {time.perf_counter() - started:.0f} s ("
          + ", ".join(f"{name} {seconds:.0f} s" for name, seconds in times.items())
          + (f"; {routes}" if routes else "") + ").")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("config", help="the scratch settings the hook wrote")
    parser.add_argument("out", help="a folder for the printed plans, Do next and the truths' output")
    args = parser.parse_args(argv)
    return run(args.config, Path(args.out))


def leave(code: int, out: Path) -> None:
    """End the process at once, once everything it wrote is written.

    Measured on 20 September: after the last line was printed the interpreter
    took another 17 s to take the loaded world apart object by object - work
    nobody reads.  So the streams and the log files are flushed, the exit
    functions are run (the tests package removes its temporary folder there, and
    says which truths were skipped - into the truths' own file, as the hook's
    redirect always put them), and the process ends with its answer.
    """
    import atexit
    import contextlib
    import logging
    import os

    sys.stdout.flush()
    sys.stderr.flush()
    logging.shutdown()
    try:
        with open(out / "truths.txt", "a", encoding="utf-8") as heard, \
                contextlib.redirect_stdout(heard):
            atexit._run_exitfuncs()                  # noqa: SLF001 - the exit functions, run now
    except OSError:
        atexit._run_exitfuncs()                      # noqa: SLF001
    sys.stdout.flush()
    os._exit(code)


if __name__ == "__main__":  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    answer = main()
    leave(answer, Path(sys.argv[2]) if len(sys.argv) > 2 else Path("."))
