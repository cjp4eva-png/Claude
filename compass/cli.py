"""The Compass command line, written for someone who is not a developer.

    python -m compass init              create the settings file
    python -m compass status            what is loaded, which version, how old
    python -m compass refresh [names]   pull every source that is due (--force: all of them)
    python -m compass review NAME       show an update that was held back
    python -m compass adopt NAME        put a held-back update into use
    python -m compass reject NAME       discard a held-back update

Every command says plainly whether it worked and, if not, what to do.
"""

from __future__ import annotations

from .words import agreeing, counted

import argparse
import datetime as _dt
import json
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Sequence

from gw2api.cli import BAD, INFO, OK, report_failure
from gw2api.client import GW2Client
from gw2api.observability import configure_logging, fields, get_logger
from gw2api.storage import write_json_atomically
from gw2api.storage import ensure_directories
from gw2api.settings import (
    DEFAULT_CONFIG_DIR,
    DEFAULT_CONFIG_FILENAME,
    Settings,
    example_config,
    expand_path,
    load_settings,
)

from .account import AccountState
from .archive import human_bytes
from .graph import (DropResearch, ForgeResearch, Graph, MarketData, MysticCraftingData, Places, ReferenceData,
                    SalvageResearch, format_gold)
from .graph.currencies import HEADING, derive, describe
from .graph.factory import build_graph, rates_path
from .graph.loaders import LookupError_
from .http import HttpClient
from .manifest import parse_time
from .gw2app import read_health as read_gw2app_health
from .market import InstanceLock, MarketRecorder, RecorderAlreadyRunning, read_health
from .pipeline import ReferenceStore, RefreshOutcome
from .gw2app import Gw2AppPuller
from .sources.arenanet import read_rows as read_reference_rows
from .sources.estreya import load_events
from .sources.wiki_events import load as load_event_facts, write_named
from .projects import (Earned, EarnedTable, Index as ProjectIndex, Project, ProjectStore,
                       RequirementData, collection_goals,
                       legendary_goals, load_gw2app_sources, load_minis, load_wardrobe_sources,
                       load_wiki_item_ids, matches as project_matches, overlaps, plan_all,
                       rank_dead_ends, walk_all, what_he_holds, PRIORITIES, RULE)
from .sources.legendaries import load_legendaries
from .screens import item as item_screen
from .screens.projects import print_plan
from .sources.wiki_acquisition import load_acquisition_text
from .server import AppState, make_server
from .window import run_window
from .series import SeriesStore
from .transactions import Ledger, MANUAL_KINDS, add_manual, read_manual
from .sources import all_sources
from .sources.arenanet import read_rows
from .watchlist import Watchlist

LOG_FILENAME = "compass.log"


def log_file_for(args: "argparse.Namespace | None" = None, role: str = "") -> str:
    """The log file this process writes to: one per kind of process.

    Every Compass process used to write to compass.log.  At its five-megabyte
    cap the rollover tried to rename a file the recorder, the puller, a wiki
    refresh and two servers all held open; Windows refuses that, and every one
    of them went quiet for five hours with nothing to say so.  A file per kind
    of process means the rename only ever touches a file one process holds.

    The name comes from the command, so a command added later gets its own file
    without anyone remembering to arrange it.
    """
    said = role or (getattr(args, "command", "") or "")
    said = "".join(c if c.isalnum() or c == "-" else "-" for c in str(said)).strip("-").lower()
    return f"compass-{said}.log" if said else LOG_FILENAME


def _load(args: argparse.Namespace) -> tuple[Settings, ReferenceStore]:
    settings = load_settings(args.config)
    # These commands print their own plain-English summary; the log file keeps
    # the detailed record.  Echoing every log line as well would bury the summary.
    configure_logging(
        replace(settings.logging, console=False),
        secrets=[settings.api_key] if settings.api_key else [],
        filename=log_file_for(args),
    )
    ensure_directories(settings)
    client: list[GW2Client] = []

    def client_provider() -> GW2Client:
        # Built on first use, so 'status' and the file-backed sources never
        # open the gap database or touch the network for nothing.
        if not client:
            client.append(GW2Client.from_settings(settings))
        return client[0]

    http = HttpClient.from_settings(settings)
    from .verify import verifier

    # The golden questions are part of adopting, by hand as much as by the job:
    # a copy that no longer answers them is put back where it came from.  They
    # ride on the same switch as the contracts, because a test world holds a
    # handful of rows on purpose and neither guard is written for that.
    return settings, ReferenceStore(settings, all_sources(settings, client_provider, http),
                                    verify=verifier(settings) if settings.reference.check_contracts else None)


def _when(stamp: str | None) -> str:
    """Timestamps are stored in UTC; people read them in local time."""
    parsed = parse_time(stamp)
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M") if parsed else "-"


def _counts(counts: dict[str, int], limit: int = 4) -> str:
    if not counts:
        return "-"
    shown = list(counts.items())[:limit]
    text = ", ".join(f"{k} {v:,}" for k, v in shown)
    return text + (", ..." if len(counts) > limit else "")


# --------------------------------------------------------------------------- #
# Commands                                                                    #
# --------------------------------------------------------------------------- #

def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.config) if args.config else Path(expand_path(DEFAULT_CONFIG_DIR)) / DEFAULT_CONFIG_FILENAME
    if target.exists() and not args.force:
        print(f"{INFO} {target} already exists. Nothing was changed.")
        print("       Use --force to overwrite it (your current settings would be lost).")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    # The example config carries a placeholder key that the loader refuses on
    # purpose.  Reference data needs no key at all, so start without one.
    config = example_config()
    config["api_key"] = None
    target.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"{OK} Created {target}")
    print()
    print("Next steps:")
    print(f"  1. Check that reference.local_files_directory in that file points at the folder")
    print(f"     holding your Mystic Crafting database, wardrobe file and event schedule.")
    print(f"  2. Run:  python -m compass refresh")
    print(f"  3. Run:  python -m compass status   to see what was loaded")
    print()
    print("An API key is not needed for the reference data, so none is set. When account")
    print('features are added, put your key in the same file:  "api_key": "your-key-here"')
    return 0


def _not_pulled_here(contract: Any, reference_dir: str | Path) -> set[str]:
    """Which of a group's datasets this PC has never pulled.

    A group contract names one dataset per requirement, and each is a folder of
    its own.  No folder, or an empty one, means the refresh job has not fetched
    it here yet - which is not the data being short (block 11, section 12).
    """
    if contract.unit != "dataset" or not reference_dir:
        return set()
    found = set()
    for requirement in contract.requires:
        folder = Path(reference_dir) / requirement.name
        if not folder.is_dir() or not any(folder.iterdir()):
            found.add(requirement.name)
    return found


def _contract_line(dataset: str, counts: dict, fetched_at: str = "",
                   reference_dir: str | Path = "", older_code: bool = False) -> str:
    """Whether this dataset satisfies its contract, or exactly what is missing.  ``older_code``: the copy in use was
    made by older code than the source's (its builder moved) - a count the contract asks for since then is not the
    copy's fault (block 49: Snow Crows' AccessiBuilds count; the refresh job makes the copy again at its next pass)."""
    from .contracts import check, load_contracts

    contracts = load_contracts()
    contract = contracts.get(dataset)
    if contract is None:
        for group in contracts.values():
            requirement = group.requirement(dataset)
            if requirement is None:
                continue
            held = int(counts.get("records", counts.get("rows", sum(counts.values()) if counts else 0)))
            if held >= requirement.minimum:
                return f"contract satisfied ({held:,} of at least {requirement.minimum:,})"
            return f"contract NOT satisfied - {held:,} of at least {requirement.minimum:,}"
        return "no contract for this one"
    if not counts:
        return "contract not checked: nothing counted yet"
    # A dataset of a group that has never been pulled on this PC is held out of
    # the count and said plainly, rather than read as a dataset that is short.
    waiting = _not_pulled_here(contract, reference_dir) - set(counts)
    waiting |= {name for name in _not_pulled_here(contract, reference_dir)
                if not counts.get(name)}
    if waiting:
        from .contracts.contract import Contract

        contract = Contract(dataset=contract.dataset, what=contract.what, unit=contract.unit,
                            measured_at=contract.measured_at,
                            requires=tuple(r for r in contract.requires if r.name not in waiting),
                            minimum_total=contract.minimum_total)
        counts = {k: v for k, v in counts.items() if k not in waiting}
    # The copy in use judged as the refresh judged it (block 48, (a); the block-47 report's Finding 1): his marker
    # packs read as exactly the packs his Blish folders list, every one whole, and the network built from them, pass the
    # count floors the refresh set aside for them - each still required to be there - and the line says so.
    aside_words = ""
    if reference_dir:
        from .routes.source import floors_set_aside_in_use

        aside, aside_words = floors_set_aside_in_use(dataset, reference_dir)
        contract = contract.with_floors_set_aside(aside)
    result = check(contract, counts)
    if aside_words and result.ok:
        return f"contract satisfied ({result.checked} checked; {aside_words})"
    if waiting and result.ok:
        return (f"{result.describe()}; {len(waiting)} not pulled on this PC yet: "
                + ", ".join(sorted(waiting)[:4]) + ("..." if len(waiting) > 4 else ""))
    if result.missing and older_code:
        return (f"contract not checked: this copy was made by older code, before it counted "
                f"{', '.join(result.missing)} - the refresh job makes it again at its next pass")
    if result.missing and fetched_at and contract.measured_at and fetched_at[:10] < contract.measured_at[:10]:
        # The copy in use was adopted before this contract was written, so these
        # counts were never taken against it.  That is not the same as the data
        # lacking them, and saying so would send him hunting a problem that may
        # not be there.
        return (f"contract not checked: this copy was adopted on {fetched_at[:10]}, before the contract "
                f"was written on {contract.measured_at[:10]} - run:  "
                f"python -m compass refresh {dataset} --force")
    return result.describe()


def cmd_status(args: argparse.Namespace) -> int:
    settings, store = _load(args)
    print("Reference data")
    print(f"  reference folder       {store.root}")
    print(f"  hand-loaded files      {settings.reference.local_files_directory}")
    print(f"  manifest               {store.manifest.path}"
          f"{'' if store.manifest.path.is_file() else '  (not created yet - run refresh)'}")
    # The week after a patch, while it lasts: everything a game update touches
    # is read daily as well as on its own clock, and a screen that does not say
    # so leaves him wondering why yesterday's source was read again today.
    from .refresh import daily_words

    said = daily_words(settings)
    if said:
        print(f"  after a game update    {said}")
    print()
    rows = store.status_rows()
    attention = 0
    for row in rows:
        status = row["status"]
        if status == "never loaded":
            mark = INFO
            attention += 1
        elif status == "current" and not row["overdue"] and row["file_present"]:
            mark = OK
        else:
            mark = BAD if status in ("failed", "stale") or not row.get("file_present", True) else INFO
            attention += 1
        headline = status + (" (overdue for a refresh)" if row.get("overdue") else "")
        if row.get("file_present") is False and status != "never loaded":
            headline += " - FILE MISSING"
        print(f"{mark} {row['source']}: {headline}")
        print(f"       {row['description']}")
        if status != "never loaded":
            cadence = (f"refresh every {counted(row['cadence_days'], 'day')}" if row["cadence_days"] > 0
                       else "refreshes when the game updates" if row["group"] == "api"
                       else "pinned - refreshes only with --force")
            print(f"       version {row.get('version') or '-'}  |  loaded {_when(row.get('fetched_at'))}"
                  # The last time anything looked, by whatever means: a file
                  # stat'd on the NAS counts, or a source checked daily would
                  # show a date from a week ago beside "current".
                  f"  |  checked {_when(row.get('last_checked') or row.get('last_verified'))}"
                  f"  |  {cadence}"
                  f"{'' if row['auto_adopt'] else '  |  changes need review'}")
            print(f"       {_counts(row.get('record_counts') or {})}")
            # A dataset Compass builds by code, whose rules have moved on, says
            # so here rather than looking simply "current" until a clock agrees.
            if row.get("due") and row.get("due_reason") == "builder changed":
                print(f"       {INFO} due at the next pass: builder changed")
            # The same line `check` prints, the copy in use judged as the refresh judged it (block 48, (a)).
            contract_words = _contract_line(row['source'], row.get('record_counts') or {}, row.get('fetched_at') or '',
                                            settings.reference.directory,
                                            older_code=row.get("due_reason") == "builder changed")
            print(f"       {contract_words}")
        if row.get("failure_reason"):
            print(f"       last problem: {row['failure_reason']}")
        pending = row.get("pending")
        if pending:
            print(f"       waiting for review: version {pending.get('upstream_version') or '-'} fetched "
                  f"{_when(pending.get('fetched_at'))} - run 'python -m compass review {row['source']}'")
    print()
    # What is keeping them current, and whether it is running.  A source that is
    # "current" because nobody has asked in a week is not the same thing.
    print_refresh_section(settings)
    print()
    # Which commit each program runs, as its own health file says it (block 51, section 3).
    from .health import program_commits

    print("Programs, and the commit each runs")
    for name, commit in program_commits(settings):
        print(f"  {name:<22} {commit}")
    print()
    attention += _print_logs(settings)
    if attention == 0:
        print(f"{OK} All {len(rows)} reference sources are loaded and current.")
    else:
        print(f"{INFO} {attention} of {len(rows)} sources need attention (see above).")
    return 0


#: A log older than this, for a process that should still be running, is not
#: quiet - it has stopped saying anything, and that is what went unnoticed for
#: five hours.
LOG_STALE_MINUTES = 30


def _print_logs(settings: Settings) -> int:
    """Every log file, how old it is, and whether that is a problem.

    Silence is the one failure a log cannot report itself, so something has to
    look at the logs rather than only read them.  A rollover that Windows
    refused - which is what happened - leaves a file frozen at exactly its cap
    with nobody the wiser.
    """
    directory = Path(settings.logging.directory)
    files = sorted(directory.glob("compass*.log")) if directory.is_dir() else []
    print("Logs")
    print(f"  log folder             {directory}")
    if not files:
        print(f"{INFO} no log files yet")
        return 0
    cap = int(settings.logging.max_file_size_mb * 1024 * 1024)
    problems = 0
    now = _dt.datetime.now(tz=_dt.timezone.utc)
    for path in files:
        stat = path.stat()
        written = _dt.datetime.fromtimestamp(stat.st_mtime, tz=_dt.timezone.utc)
        minutes = (now - written).total_seconds() / 60
        size = f"{stat.st_size / (1024 * 1024):.1f} MB"
        said = f"{path.name}: last written {_when(written.isoformat())}, {size}"
        if stat.st_size >= cap and minutes > LOG_STALE_MINUTES:
            problems += 1
            print(f"{BAD} {said} - sitting on its {settings.logging.max_file_size_mb:g} MB cap and not "
                  f"growing: the rollover was refused and this log has stopped")
        elif minutes > LOG_STALE_MINUTES:
            print(f"{INFO} {said} - nothing for {minutes / 60:.1f} h; fine if that process is not "
                  f"running, a problem if it is")
        else:
            print(f"{OK} {said}")
    print()
    return problems


def _print_outcome(outcome: RefreshOutcome) -> None:
    marks = {"adopted": OK, "unchanged": OK, "not_due": INFO, "needs_review": INFO,
             "rejected": BAD, "failed": BAD}
    print(f"{marks.get(outcome.action, INFO)} {outcome.source}: {outcome.action.replace('_', ' ')} - {outcome.message}")
    if outcome.version and outcome.action in ("adopted", "needs_review"):
        print(f"       version {outcome.version}")
    if outcome.counts and outcome.action in ("adopted", "needs_review", "rejected"):
        print(f"       {_counts(outcome.counts, limit=6)}")
    for line in outcome.changes[:8]:
        print(f"       change: {line}")
    if len(outcome.changes) > 8:
        print(f"       ... and {len(outcome.changes) - 8} more (see the log)")


def cmd_refresh(args: argparse.Namespace) -> int:
    _, store = _load(args)
    outcomes = store.refresh_all(args.sources, force=args.force)
    for outcome in outcomes:
        _print_outcome(outcome)
    problems = [o for o in outcomes if o.problem]
    held = [o for o in outcomes if o.action == "needs_review"]
    print()
    if problems:
        print(f"{BAD} {counted(len(problems), 'source')} could not be refreshed. The copies already loaded "
              f"(if any) are still in use. See {Path(store.settings.logging.directory) / LOG_FILENAME}.")
        return 1
    if held:
        print(f"{INFO} {counted(len(held), 'update')} held back for review: "
              + ", ".join(f"python -m compass review {o.source}" for o in held))
    else:
        print(f"{OK} Reference data is up to date.")
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    _, store = _load(args)
    store.source_named(args.source)
    entry = store.manifest.get(args.source)
    if entry is None or not entry.pending:
        print(f"{INFO} {args.source}: nothing is waiting for review.")
        return 0
    pending = entry.pending
    print(f"{args.source}: an update is waiting for review")
    print(f"  current   version {entry.upstream_version or '-'}, loaded {_when(entry.fetched_at)}")
    print(f"  proposed  version {pending.get('upstream_version') or '-'}, fetched {_when(pending.get('fetched_at'))}")
    print(f"            from {pending.get('origin') or '-'}")
    print()
    print("  record counts, current -> proposed")
    before, after = entry.record_counts, pending.get("record_counts") or {}
    for key in sorted(set(before) | set(after)):
        b, a = before.get(key), after.get(key)
        flag = "" if b == a else "   <- changed"
        print(f"    {key:28} {b if b is not None else '-':>10} -> {a if a is not None else '-':<10}{flag}")
    changes = pending.get("changes") or []
    if changes:
        print()
        print("  what changed")
        for line in changes:
            print(f"    {line}")
    print()
    print(f"To put it into use:  python -m compass adopt {args.source}")
    print(f"To discard it:       python -m compass reject {args.source}")
    return 0


def cmd_adopt(args: argparse.Namespace) -> int:
    _, store = _load(args)
    outcome = store.adopt_pending(args.source)
    _print_outcome(outcome)
    return 0 if outcome.action == "adopted" else 1


def cmd_reject(args: argparse.Namespace) -> int:
    _, store = _load(args)
    outcome = store.reject_pending(args.source)
    _print_outcome(outcome)
    return 0 if outcome.action == "unchanged" else 1


# --------------------------------------------------------------------------- #
# Market recorder                                                             #
# --------------------------------------------------------------------------- #

def _recorder(args: argparse.Namespace) -> tuple[Settings, MarketRecorder]:
    settings = load_settings(args.config)
    configure_logging(replace(settings.logging, console=False),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(role="recorder"))
    ensure_directories(settings)
    client = GW2Client.from_settings(settings)
    watchlist = Watchlist(settings.market.watchlist_file)
    return settings, MarketRecorder(client, settings, watchlist=watchlist)


def _print_run(run) -> None:  # type: ignore[no-untyped-def]
    if run.error and not run.records:
        print(f"{BAD} {run.name}: {run.error}")
        return
    mark = INFO if run.interrupted else OK
    detail = (f"{run.records:,} records" + (f", {run.missing} missing" if run.missing else "")
              + (f", {run.requests} requests" if run.requests else "") + f", {run.seconds:.1f}s")
    note = " (interrupted - resumes next run)" if run.interrupted else ""
    note += " (OVERRAN its interval)" if run.overran else ""
    print(f"{mark} {run.name}: {detail}{note}")
    for problem in run.problems[:3]:
        print(f"       note: {problem}")


def cmd_market_run(args: argparse.Namespace) -> int:
    settings, recorder = _recorder(args)
    LAST_WORDS.append(recorder.write_ended)
    try:
        lock = InstanceLock(recorder.state_dir / "recorder.lock").acquire(note="once" if args.once else "run")
    except RecorderAlreadyRunning as exc:
        # One line in the log, one line on screen (none when there is no screen), exit 0.
        recorder.log.info("market recorder not started: another copy is already running on this computer")
        print(f"{INFO} {exc}.")
        return 0
    args._lock = lock          # held until the process exits
    ok, reason = recorder.holdings_available()
    if not ok and reason:
        print(f"{INFO} holdings: {reason}")
    if args.once:
        for run in recorder.run_once(force=args.force):
            _print_run(run)
        print(f"\n{OK} Done. Health: {recorder.state_dir / 'market-health.json'}")
        return 0
    m = settings.market
    print(f"{OK} Recording: watchlist depth every {m.watchlist_interval_minutes:g} min, prices every "
          f"{m.prices_interval_minutes:g} min, full depth every {m.listings_interval_minutes:g} min, "
          f"holdings and wallet every {m.holdings_interval_minutes:g} min, what the account has "
          f"finished every {m.account_interval_minutes:g} min. Press Ctrl+C to stop.")
    print(f"       Archive: {recorder.archive_root}")
    print(f"       Log:     {Path(settings.logging.directory) / LOG_FILENAME}")
    stop = threading.Event()
    try:
        recorder.run_forever(stop=stop, max_cycles=args.cycles)
    except KeyboardInterrupt:
        stop.set()
        recorder.write_health()
        print(f"\n{OK} Stopped. Progress was saved - the next run continues where this left off.")
        return 0
    print(f"\n{OK} Finished after {counted(recorder.cycles, 'cycle')}.")
    return 0


#: What a detached start needs on Windows.  DETACHED_PROCESS: no console, ever.
#: CREATE_NEW_PROCESS_GROUP: a Ctrl+C in the launching window is not passed on.
#: CREATE_BREAKAWAY_FROM_JOB: leave the launcher's job object, so a program that
#: tears its own process tree down on exit or update cannot take this with it.
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000

LAUNCHERS = {"market": "Market Recorder (no window).pyw", "gw2app": "gw2app Puller (no window).pyw",
             "refresh": "Refresh Job (no window).pyw"}


def start_job(which: str, *, config: str | None = None) -> tuple[int | None, bool, str]:
    """Start one background job through its windowless launcher, detached: its pid,
    whether it left the launching program's process group, and why not, if it did not
    start.  ``config`` names the settings file it reads (the Compass Recorder hands on
    its own, block 23, section 3); the launcher itself is unchanged - the settings take
    the file from GW2_CONFIG when no --config is given."""
    import subprocess

    from gw2api.settings import CONFIG_PATH_ENV

    launcher = Path(__file__).resolve().parent.parent / LAUNCHERS[which]
    if not launcher.is_file():
        return None, False, f"Cannot find {launcher.name} beside the program."
    return start_windowless([str(launcher)], cwd=launcher.parent, config=config)


def windowless_runtime() -> Path:
    """pythonw.exe beside the running Python, or the console one where there is none."""
    runtime = Path(sys.executable)
    pythonw = runtime.with_name("pythonw.exe")
    return pythonw if pythonw.is_file() else runtime


def start_windowless(arguments: list[str], *, cwd: Path, config: str | None = None) -> tuple[int | None, bool, str]:
    """Start ``pythonw <arguments>`` detached, in no one's process tree: its pid, whether it
    left the launching program's process group, and why not, if it did not start.  The one
    way every background job is started - the three through their launchers, the door
    (phone 1, section 5) as ``pythonw -m compass door run``, with no launcher file."""
    import subprocess

    from gw2api.settings import CONFIG_PATH_ENV

    env = dict(os.environ)
    if config:
        env[CONFIG_PATH_ENV] = str(Path(config).resolve())
    flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB
    command = [str(windowless_runtime()), *arguments]
    for attempt_flags in (flags, flags & ~CREATE_BREAKAWAY_FROM_JOB):
        try:
            process = subprocess.Popen(command, creationflags=attempt_flags, close_fds=True,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       cwd=str(cwd), env=env)
        except OSError as exc:
            if attempt_flags is flags:
                continue                       # this job forbids breakaway; take what we can get
            return None, False, f"Could not start it: {exc}"
        return process.pid, bool(attempt_flags & CREATE_BREAKAWAY_FROM_JOB), ""
    return None, False, "Could not start it."


def _start_detached(which: str) -> int:
    """Start a background process so that nothing about who asked can reach it.

    Why this exists: on 2026-09-10 the recorder was started from inside another
    program's process tree, and when that program updated itself at 20:47 the
    recorder went with it - Windows reported a cross-process hang and closed it,
    because pythonw.exe is a windowed program with no message loop and cannot
    answer a shutdown request.  Started this way it is in no one's tree.
    """
    pid, broke_away, problem = start_job(which)
    if pid is None:
        print(f"{BAD} {problem}")
        return 1
    print(f"{OK} Started, no window, pid {pid}."
          + ("" if broke_away else "  (It could not leave the launching program's process group,"
                                   " so close that program's window rather than ending it abruptly.)"))
    print("       It writes to the log; a second copy would exit at once, so this is safe to repeat.")
    return 0


def cmd_market_start(args: argparse.Namespace) -> int:
    return _start_detached("market")


def cmd_gw2app_start(args: argparse.Namespace) -> int:
    return _start_detached("gw2app")


def cmd_gw2app_run(args: argparse.Namespace) -> int:
    """The gw2.app puller, in its own process: its own lock, its own rate limit, its
    own cache.  Nothing about it touches the ArenaNet recorder, which is why it was
    moved out of it."""
    settings = load_settings(args.config)
    configure_logging(replace(settings.logging, console=not args.quiet),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(role="gw2app"))
    ensure_directories(settings)
    log = get_logger("gw2app")
    lock_path = Path(settings.storage.state_directory) / "gw2app" / "puller.lock"
    try:
        lock = InstanceLock(lock_path).acquire(note="run")
    except RecorderAlreadyRunning as exc:
        log.info("gw2app puller not started: another copy is already running on this computer")
        print(f"{INFO} {exc}.")
        return 0
    args._lock = lock                            # held until the process exits
    from .graph.loaders import ReferenceData

    puller = Gw2AppPuller(
        settings,
        item_ids=lambda: sorted(ReferenceData.load(settings.reference.directory).items),
        tradable_ids=lambda: sorted(_tradable_ids(settings)),
        priority_ids=lambda: sorted(_priority_ids(settings)),
        # Asked once, when a game update starts a re-read: what his plans need
        # is read again before what he merely holds, and that before the rest.
        plan_ids=lambda: sorted(_plan_item_ids(args)),
    )
    LAST_WORDS.append(puller.write_ended)
    stop = threading.Event()
    # The refresh job rides with this one rather than having a scheduled task of
    # its own.  Its own process, its own lock: this only ever starts it.
    keeper = threading.Thread(target=_keep_the_refresh_job_running, args=(settings, stop),
                              name="compass-refresh-keeper", daemon=True)
    keeper.start()
    if not settings.market.gw2app_enabled:
        # The setting means what it says (block 41, section 3): nothing is pulled, the refresh job still kept
        # running, and the health file says so while the program waits.
        log.info("gw2app puller switched off in the settings %s",
                 fields(setting="market.gw2app_enabled", note="nothing is pulled; the refresh job is still kept running"))
        print(f"{INFO} The gw2.app puller is switched off in the settings (market.gw2app_enabled is false): nothing "
              f"is pulled. The refresh job is still kept running. Press Ctrl+C to stop.")
        try:
            puller.wait_switched_off(stop)
        except KeyboardInterrupt:
            stop.set()
        return 0
    print(f"{OK} Pulling gw2.app into {puller.root} at up to "
          f"{settings.market.gw2app_rate_per_second:g} requests a second. Press Ctrl+C to stop.")
    # No Peu Research Center lane here since block 41 (section 6; his 163): the refresh job's own source reads it,
    # at a game update and never on a weekly clock - the one place Compass asks that site anything.
    try:
        puller.run(stop)
    except KeyboardInterrupt:
        stop.set()
        puller.write_health()
        print(f"\n{OK} Stopped. The cache is the resume point - the next run carries on where this left off.")
    return 0


#: How often the puller looks to see whether the refresh job is still running.
#: It asks the lock, which answers exactly and at once, so this interval is the
#: whole delay between a job dying and its replacement starting.
REFRESH_KEEPER_SECONDS = 60.0


def _keep_the_refresh_job_running(settings: Settings, stop: threading.Event) -> None:
    """Start the refresh job if it is not running, and keep checking.

    It is hosted here because the puller's scheduled task already runs all day;
    registering a second task is a second thing to go wrong on a new machine.
    The job holds its own lock, so a second copy exits at once; a job that is
    alive and has said nothing for five minutes is replaced (see
    ``keep_the_refresh_job``).
    """
    log = get_logger("gw2app")
    while not stop.is_set():
        try:
            keep_the_refresh_job(settings, log)
        except Exception as exc:  # noqa: BLE001 - the puller's own work comes first
            log.warning("could not start the refresh job: %s", exc)
        if stop.wait(REFRESH_KEEPER_SECONDS):
            return


#: How long a refresh job may say nothing, while its process is alive, before the
#: keeper takes it for frozen.  It writes a heartbeat every minute, whatever it is doing.
REFRESH_FROZEN_MINUTES = 5.0


def keep_the_refresh_job(settings: Settings, log: Any, *, now: "_dt.datetime | None" = None,
                         start: Any = None, end: Any = None) -> str:
    """One look: start a job that is not running, and replace one that is frozen.

    A frozen job holds its lock for as long as its process lives, so a fresh one
    is refused and nothing ever replaces it: on 16 September the health window told
    him to end it in Task Manager "and the task starts a fresh copy", and there is
    no task.  So the keeper does it - a job whose heartbeat is five minutes old
    while its process is alive is ended, and a fresh one is started straight after.

    Returns what it did: "started", "replaced", or "".
    """
    from .processes import look_at, pid_in
    from .refresh import LOCK_FILENAME, STATE_DIRNAME, health_age_minutes, is_running, read_health

    start = start or (lambda: _start_detached("refresh"))
    end = end or end_process
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    if not is_running(settings):
        log.info("refresh job is not running; starting it")
        start()
        return "started"
    health = read_health(settings)
    age = health_age_minutes(health, now)
    if age is None or age < REFRESH_FROZEN_MINUTES:
        return ""
    folder = Path(settings.storage.state_directory) / STATE_DIRNAME
    pid = pid_in(folder / "refresh.pid")
    running = look_at(pid)
    if running is None:
        return ""
    heard = parse_time(str((health or {}).get("written_at") or ""))
    heard_words = heard.astimezone().strftime("%H:%M") if heard else "?"
    log.warning("refresh job frozen %s", fields(pid=pid, heard=heard_words, minutes=round(age, 1),
                                                note="its process is alive and it has said nothing; "
                                                     "ending it and starting a fresh one"))
    if not end(pid):
        log.warning("could not end the frozen refresh job pid=%s", pid)
        return ""
    for _ in range(50):                               # the lock goes with the process
        if not is_running(settings):
            break
        time.sleep(0.2)
    start()
    log.info("refresh job replaced %s", fields(ended=pid, note="a fresh one was started"))
    return "replaced"


def end_process(pid: int) -> bool:
    """End one process by its pid.  Only ever asked for a refresh job the keeper found frozen."""
    if sys.platform != "win32":
        import signal

        try:
            os.kill(int(pid), signal.SIGTERM)
            return True
        except OSError:
            return False
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x0001, False, int(pid))       # PROCESS_TERMINATE
    if not handle:
        return False
    try:
        return bool(kernel32.TerminateProcess(handle, 1))
    finally:
        kernel32.CloseHandle(handle)


#: How recent the door's heartbeat must be for its pid to be believed.  It beats
#: every ten seconds; a pid in a file older than this may belong to anything now.
DOOR_BEAT_BELIEVED_SECONDS = 120.0


def door_running(settings: Settings, now: "_dt.datetime | None" = None) -> Any:
    """The door's process, if its heartbeat is fresh and the pid in it is alive; otherwise None."""
    from .mcp.door import read_health as read_door_health
    from .processes import look_at

    health = read_door_health(settings.storage.state_directory)
    if not health.get("alive") or not health.get("pid"):
        return None
    written = parse_time(str(health.get("written_at") or ""))
    now = now or _dt.datetime.now(tz=_dt.timezone.utc)
    if written is None or (now - written).total_seconds() > DOOR_BEAT_BELIEVED_SECONDS:
        return None
    return look_at(int(health["pid"]))


def _tradable_ids(settings: Settings) -> set[int]:
    """What the recorder last saw as tradable, read from its own files - the puller
    never asks ArenaNet for anything."""
    try:
        from .graph.loaders import MarketData
        market = MarketData.load(settings.storage.directory)
        return set(market.prices)
    except Exception:  # noqa: BLE001 - an empty set just means "no priority order yet"
        return set()


def _priority_ids(settings: Settings) -> set[int]:
    """The watchlist and what the account holds: pulled first, so the items the owner
    actually looks at get their history before the long tail."""
    ids: set[int] = set()
    try:
        ids |= Watchlist(settings.market.watchlist_file).ids()
    except Exception:  # noqa: BLE001
        pass
    try:
        account = AccountState.load(settings.storage.directory)
        ids |= set(account.holdings)
    except Exception:  # noqa: BLE001
        pass
    return ids


def _plan_item_ids(args: argparse.Namespace) -> set[int]:
    """Every item his current plans name, for the puller to read first.

    The plans are built unpriced on purpose: which items a plan names barely
    moves with the hour's prices, and pricing them writes his currency rates
    and his named-events file - side effects a background puller has no
    business having.  A world that will not build is no answer and no failure;
    the caller falls back to what he holds.
    """
    from .projects import plan_all

    world = _project_world(args)
    plans, _ = plan_all(world.store, graph=world.graph, earned=world.earned, data=world.data,
                        achievements=world.achievements, index=world.index,
                        acquisition_text=world.acquisition_text, masteries=world.masteries,
                        events=world.events, event_facts=world.event_facts, seen=world.seen)
    return {int(line.item_id) for plan in plans.values() for line in plan.lines
            if line.item_id is not None}


def cmd_refresh_job_run(args: argparse.Namespace) -> int:
    """The refresh job, in its own process: its own lock, its own log, its own
    health file.  Never inside the recorder - a chunked item load takes minutes
    and the five-minute price sweep must not queue behind it."""
    from .refresh import LOCK_FILENAME, STATE_DIRNAME, RefreshJob

    settings = load_settings(args.config)
    configure_logging(replace(settings.logging, console=not args.quiet),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(role="refresh"))
    ensure_directories(settings)
    log = get_logger("refresh")
    lock_path = Path(settings.storage.state_directory) / STATE_DIRNAME / LOCK_FILENAME
    try:
        lock = InstanceLock(lock_path).acquire(note="run")
    except RecorderAlreadyRunning as exc:
        log.info("refresh job not started: another copy is already running on this computer")
        print(f"{INFO} {exc}.")
        return 0
    args._lock = lock                            # held until the process exits
    job = RefreshJob(settings)
    LAST_WORDS.append(job.write_ended)
    print(f"{OK} Refresh job: checking every "
          f"{settings.reference.refresh_interval_minutes:g} min at up to "
          f"{settings.reference.refresh_requests_per_second:g} requests a second. Press Ctrl+C to stop.")
    stop = threading.Event()
    try:
        job.run(stop, max_passes=args.passes if getattr(args, "passes", None) else None)
    except KeyboardInterrupt:
        stop.set()
        job.doing = "stopped"
        job.write_health()
        print(f"\n{OK} Stopped. Whatever was part-way through is kept; the next run carries on.")
    return 0


def cmd_refresh_job_start(args: argparse.Namespace) -> int:
    return _start_detached("refresh")


def cmd_refresh_job_status(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    print_refresh_section(settings)
    return 0


def print_refresh_section(settings: Settings) -> int:
    """The Refresh section of the status screen.  Returns how many need attention."""
    from .refresh import health_age_minutes, read_health

    now = _dt.datetime.now(tz=_dt.timezone.utc)
    health = read_health(settings)
    print("Refresh job")
    if health is None:
        print(f"{INFO} It has not run yet. Start it with:  python -m compass refresh-job start")
        return 0
    age = health_age_minutes(health, now)
    alive = bool(health.get("alive")) and age is not None and age < 5
    mark = OK if alive else BAD
    said = "never" if age is None else _age_words(age)
    print(f"{mark} {'running' if alive else 'not running'} - last said something {said}")
    print(f"       doing: {health.get('doing') or 'nothing'}"
          + (f"   ({health['source']}"
             + (f", {health['progress']}" if health.get("progress") else "") + ")"
             if health.get("source") else ""))
    print(f"       {counted(health.get('passes', 0), 'check')}, {counted(health.get('adoptions', 0), 'adoption')}, "
          f"every {health.get('interval_minutes', 0):g} min, next {_when(health.get('next_due'))}")
    update = health.get("game_update") or {}
    if update.get("seen_at"):
        behind = health.get("behind_the_update") or []
        said = (f"{counted(len(behind), 'dataset')} still from before it: " + ", ".join(behind[:4])
                if behind else "every dataset has caught up")
        print(f"       the game updated on {_weekday(update.get('seen_at'))} "
              f"(build {update.get('previous')} -> {update.get('build')}); {said}")
    elif health.get("game_build"):
        print(f"       game build {health['game_build']}, unchanged since the last check")
    last = health.get("last_adoption") or {}
    if last.get("source"):
        print(f"       last adopted {last['source']} at {_when(last.get('at'))}")
    if health.get("last_error"):
        print(f"{INFO} last problem: {health['last_error']}")
    return 0 if alive else 1


def _age_words(minutes: float) -> str:
    if minutes < 1.5:
        return "just now"
    if minutes < 90:
        from .words import minutes_ago  # the one rounding: down (block 35, 7c)
        return minutes_ago(minutes)
    if minutes < 48 * 60:
        return f"{minutes / 60:.1f} h ago"
    return f"{minutes / 1440:.1f} days ago"


def _weekday(stamp: Any) -> str:
    when = parse_time(str(stamp)) if stamp else None
    return when.astimezone().strftime("%A %Y-%m-%d") if when else "an unknown day"


def cmd_market_status(args: argparse.Namespace) -> int:
    settings, recorder = _recorder(args)
    health = read_health(settings)
    print("Market recorder")
    print(f"  archive                {recorder.archive_root}")
    if health is None:
        print(f"{INFO} It has not run yet. Start it with:  python -m compass market run")
    else:
        print(f"  last checked in        {_when(health.get('checked_at'))}")
        limiter = health.get("rate_limit") or {}
        print(f"  requests made          {health.get('requests_made', 0):,}"
              f"   rate limited {counted(limiter.get('rate_limit_hits', 0), 'time')}")
        wl = health.get("watchlist") or {}
        # The five-minute lane since block 18 (section 3): the items he watches,
        # the flips list and his open orders; what he holds rides the hourly book.
        if "lane" in wl:
            line = (f"  fast lane              {counted(wl.get('lane', 0), 'item')}: {wl.get('manual', 0)} manual, "
                    f"{wl.get('conditions', 0)} watched, {wl.get('flips', 0)} flips, {wl.get('orders', 0)} open orders")
            if wl.get("lane_stale"):
                line += f"   ({wl['lane_stale']})"
        else:
            line = f"  fast lane              {wl.get('manual', 0)} manual + {wl.get('holdings', 0)} held"
        if wl.get("holdings_reason"):
            line += f"   ({wl['holdings_reason']})"
        print(line)
        print()
        for name, info in (health.get("jobs") or {}).items():
            last = info.get("last") or {}
            if not last:
                print(f"{INFO} {name}: never run   (every {info.get('interval_minutes'):g} min)")
                continue
            problem = last.get("error")
            mark = BAD if (problem and not last.get("records")) else (INFO if last.get("interrupted") or last.get("overran") else OK)
            print(f"{mark} {name}: {last.get('records', 0):,} records"
                  + (f", {last['missing']} missing" if last.get("missing") else "")
                  + f", {last.get('seconds', 0):.0f}s   last {_when(last.get('finished_at'))}, next {_when(info.get('next_due'))}"
                  + ("   OVERRAN its interval" if last.get("overran") else "")
                  + ("   interrupted" if last.get("interrupted") else ""))
            print(f"       {info.get('description')}   (every {info.get('interval_minutes'):g} min)")
            if problem:
                print(f"       problem: {problem}")
    print()
    report = recorder.disk_report()
    series = recorder.series.usage()
    if series.get("files"):
        print(f"Price series (derived from the prices snapshots, read by the item screen): "
              f"{human_bytes(series['bytes'])} in {series['files']:,} files over {counted(series['days'], 'day')}")
        print()
    _print_archive_places(recorder)
    if not report["kinds"]:
        print(f"{INFO} No snapshots on disk yet.")
        return 0
    print("Disk")
    for kind, info in report["kinds"].items():
        print(f"  {kind:16} {human_bytes(info['bytes']):>10} in {info['files']:,} files over {counted(info['days_recorded'], 'day')}"
              f"   ~{human_bytes(info['per_day_bytes'])}/day   ~{human_bytes(info['projected_year_bytes'])}/year")
    print(f"  {'total':16} {human_bytes(report['total_bytes']):>10}"
          f"   ~{human_bytes(report['per_day_bytes'])}/day   ~{human_bytes(report['projected_year_bytes'])}/year")
    return 0


def _print_archive_places(recorder: Any) -> None:
    """Both places the raw books are: this PC's last seven days, and the NAS."""
    from . import nas
    from .archive_move import MOVED_KINDS, day_and_month

    mover = recorder.mover
    mover.count_local()
    diet = getattr(recorder, "diet", None)
    if diet is not None and diet.on:
        # The diet (block 18, section 4): nothing moves to the NAS any more.
        print("Archive (" + ", ".join(MOVED_KINDS) + ")")
        print(f"  on this PC             {mover.archive_root}")
        print(f"                         {diet.words()}")
        removed = diet.record.get("removed") or []
        if removed:
            print(f"                         removed so far: {counted(len({r.get('day') for r in removed}), 'day')}, "
                  f"{human_bytes(sum(int(r.get('bytes') or 0) for r in removed))}")
        print(f"  on the NAS             {mover.nas_root}")
        print(f"                         {diet.nas_words()}")
        print()
        return
    print("Archive (" + ", ".join(MOVED_KINDS) + ")")
    print(f"  on this PC             {mover.archive_root}")
    print(f"                         {counted(mover.local_days, 'day')}, {human_bytes(mover.local_bytes)}")
    print(f"  on the NAS             {mover.nas_root}")
    days = mover.nas_days()
    if days:
        print(f"                         {counted(len(days), 'day')}, {human_bytes(mover.nas_bytes())}, "
              f"since {day_and_month(days[0])}")
    else:
        print("                         nothing moved yet")
    waiting = mover.waiting_words()
    if waiting:
        print(f"{BAD} {waiting}")
    down = nas.words(mover.nas_root)
    if down:
        print(f"{BAD} {down}")
    print()


# --------------------------------------------------------------------------- #
# Watchlist                                                                   #
# --------------------------------------------------------------------------- #

def _item_names(settings: Settings) -> Path | None:
    path = Path(settings.reference.directory) / "api-items" / "items.jsonl"
    return path if path.is_file() else None


def _resolve_item(settings: Settings, text: str) -> tuple[int, str | None]:
    """An id, or an exact (case-insensitive) item name looked up in the reference data."""
    if text.strip().isdigit():
        item_id = int(text)
        names = _item_names(settings)
        if names is not None:
            for row in read_rows(names):
                if row.get("id") == item_id:
                    return item_id, str(row.get("name"))
        return item_id, None
    names = _item_names(settings)
    if names is None:
        raise SystemExit(f"{BAD} Item names are not loaded yet - run 'python -m compass refresh api-items' "
                         f"first, or give the item id instead of its name.")
    wanted = text.strip().lower()
    matches = [(row.get("id"), row.get("name")) for row in read_rows(names)
               if str(row.get("name", "")).lower() == wanted]
    if not matches:
        raise SystemExit(f"{BAD} No item is called '{text}'. Names must match exactly (capitalisation does not matter).")
    if len(matches) > 1:
        listing = ", ".join(f"{name} (id {item_id})" for item_id, name in matches[:8])
        raise SystemExit(f"{INFO} '{text}' matches {len(matches)} items: {listing}. Use the id instead.")
    return int(matches[0][0]), str(matches[0][1])


def cmd_watch_list(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    watchlist = Watchlist(settings.market.watchlist_file)
    entries = watchlist.entries()
    print(f"Watchlist file: {watchlist.path}")
    if not entries:
        print(f"{INFO} No manual items. The five-minute lane also takes your watch conditions, the flips list "
              f"and your open orders and listings; what you hold rides the hourly full book; "
              f"add more with:  python -m compass watch add \"Item Name\"")
        return 0
    for item_id, entry in entries:
        note = f"   {entry['note']}" if entry.get("note") else ""
        print(f"  {item_id:>7}  {entry.get('name') or '(name unknown)'}{note}")
    print(f"{OK} {counted(len(entries), 'manual item')}, plus your watch conditions, the flips list "
          f"and your open orders and listings.")
    return 0


def cmd_watch_add(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    watchlist = Watchlist(settings.market.watchlist_file)
    item_id, name = _resolve_item(settings, args.item)
    added = watchlist.add(item_id, name=name, note=args.note)
    print(f"{OK} {'Added' if added else 'Updated'} {name or item_id} (id {item_id}). "
          f"It is snapshotted every {settings.market.watchlist_interval_minutes:g} minutes from the next cycle.")
    return 0


def cmd_watch_remove(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    watchlist = Watchlist(settings.market.watchlist_file)
    item_id, name = _resolve_item(settings, args.item)
    if watchlist.remove(item_id):
        print(f"{OK} Removed {name or item_id} (id {item_id}). If the account holds it, it stays in the fast lane anyway.")
        return 0
    print(f"{INFO} {name or item_id} (id {item_id}) was not on the manual watchlist.")
    return 0


# --------------------------------------------------------------------------- #
# Value and cost (the conversion graph)                                       #
# --------------------------------------------------------------------------- #

def _graph(args: argparse.Namespace) -> tuple[Settings, Graph]:
    settings = load_settings(args.config)
    configure_logging(replace(settings.logging, console=False),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(args))
    return settings, build_graph(settings)


def cmd_gw2app(args: argparse.Namespace) -> int:
    """How the gw2.app puller is doing: what has arrived, how fast, any errors."""
    settings = load_settings(args.config)
    health = read_gw2app_health(settings)
    if health is None:
        print(f"{INFO} The gw2.app puller has not reported yet (it runs as its own program: "
              f"'python -m compass gw2app run').")
        return 0
    cached = health.get("cached", {})
    print(f"gw2.app puller  (cache: {health.get('cache')})")
    print(f"  started {_when(health.get('started_at'))}  |  last reported {_when(health.get('written_at'))}")
    if health.get("switched_off"):
        print(f"{INFO} switched off in the settings (market.gw2app_enabled is false): nothing is pulled")
    # Its item pages alone: no feed since block 40 (section 5), no price history since block 41 (section 3).
    print(f"  arrived: item pages {cached.get('items', 0):,}")
    print(f"  requests {health.get('requests', 0):,} in total, {health.get('requests_per_second_last_5_min', 0):.2f} a second over the last 5 minutes"
          + (f", using {health['memory_mb']:,.0f} MB" if health.get("memory_mb") else ""))
    print(f"  queued {counted(health.get('queued', 0), 'request')}, about {health.get('eta_hours', 0):.1f} h at that rate; passes finished {health.get('passes', 0)}")
    errors = health.get("errors", 0)
    mark = OK if not errors else INFO
    print(f"{mark} errors {errors:,}" + (f"; last: {health.get('last_error')}" if health.get("last_error") else "")
          + (f"; the site has nothing for {sum(health.get('missing', {}).values())} of the requests" if health.get("missing") else ""))
    if health.get("backoff_until"):
        print(f"{INFO} backing off until {_when(health.get('backoff_until'))} (the site asked, or failed)")
    from .graph.gw2app_data import Gw2AppData
    data = Gw2AppData(settings.reference.directory, settings.storage.state_directory)
    rotating = data.rotating_item()
    if rotating:
        print(f"  Black Lion Chest rotating item today: item {rotating[0]} (page fetched {_when(rotating[1])})")
    # The timers feed is pulled no more (block 40, section 5): the schedule and Compass's own additions are the
    # times, so there is no list of the two's differences to write.
    for kind in ("vendor-waypoint", "forge-yield"):
        path = Path(settings.storage.state_directory) / "gw2app" / f"{kind}-differences.jsonl"
        if path.is_file():
            count = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
            print(f"  {kind} differences logged so far: {count} ({path})")
    return 0


def cmd_currencies(args: argparse.Namespace) -> int:
    """Derive every wallet currency's gold ladder from the vendors, show it, save it."""
    settings, graph = _graph(args)
    only: list[int] | None = None
    if args.only:
        wanted = [w.strip().lower() for w in args.only.split(",") if w.strip()]
        only = [cid for cid, name in graph.reference.currencies.items() if name.lower() in wanted]
        missing = [w for w in wanted if w not in {graph.reference.currencies[c].lower() for c in only}]
        if missing:
            print(f"{BAD} not a currency on record: {', '.join(missing)}")
            return 1
    print(f"Deriving gold values for {'every currency' if only is None else str(len(only)) + ' currencies'} from the vendors "
          f"and recipes (routes found in passes until stable, then priced against the market)")
    started = _dt.datetime.now()
    _, rates = derive(graph, only=only, progress=lambda text: print(f"  {text}"))
    # Each figure stamped as the windows stamp it (block 34, section 10f): the gem with the exchange
    # recording it came from, each walked rate with the older of the prices and the books its walk read.
    from .graph.factory import stamp_rates

    stamp_rates(rates, graph)
    rates.priced_from = graph.market.prices_at or ""
    print(f"  took {(_dt.datetime.now() - started).total_seconds():.0f} s")
    print(f"  {_freshness_line(graph)}")
    print()
    print(HEADING)
    print()
    wallet = graph.account.wallet if graph.account is not None and graph.account.area_observed("wallet") else {}
    unresolved = []
    for cid in sorted(rates.rates, key=lambda c: (not rates.rates[c].known, rates.rates[c].name)):
        rate = rates.rates[cid]
        if only is not None and cid not in only and cid not in (1, 4):
            continue
        if not rate.known:
            unresolved.append(rate)
            continue
        for line in describe(rate, wallet.get(cid) if wallet else None):
            print(line)
        print()
    if unresolved:
        print("Dead-end log: currencies with no priced route (unknown, never zero)")
        for rate in unresolved:
            for line in describe(rate, wallet.get(rate.currency_id) if wallet else None):
                print("  " + line)
        print()
    if not args.no_save:
        # The rates, not the routes: the routes have one owner, the refresh job
        # on the recording PC ("currency-routes"), since block 13, section 1c.
        path = rates.save(rates_path(settings))
        log = path.with_name("currency-dead-ends.txt")
        log.write_text("\n".join(line for rate in unresolved for line in describe(rate)) + "\n", encoding="utf-8")
        print(f"{OK} Saved to {path} (used by 'cost' and 'value'; nothing re-prices on a timer - "
              f"this command and the window work it out when it is asked for; the routes are the "
              f"refresh job's to save); dead-end log: {log}")
    return 0


def cmd_currency_routes(args: argparse.Namespace) -> int:
    """Search the currency routes once, when the reference they rest on changed.

    The refresh job runs this as a process of its own at its start and after a
    pass that changed the reference (block 13, section 1c): the search builds a
    whole graph, and nothing builds one inside a long-running program.  It says
    one line and ends.  A viewer never runs it: the recording PC's routes reach
    it with the owner's files.
    """
    from .graph.factory import work_out_and_save_routes
    from .viewer import is_viewer

    settings = load_settings(args.config)
    if is_viewer(settings):
        print(f"{INFO} This PC reads another PC's data: the recording PC's refresh job works the currency "
              f"routes out, and they arrive here with its files.")
        return 0
    try:
        said = work_out_and_save_routes(settings, force=bool(args.force))
    except Exception as exc:                          # noqa: BLE001 - said, and the job keeps it
        print(json.dumps({"state": "failed", "error": f"{exc.__class__.__name__}: {exc}"}))
        return 1
    print(json.dumps(said))
    return 0


def _freshness_line(graph: Graph) -> str:
    ages = graph.freshness()

    def fmt(minutes):  # type: ignore[no-untyped-def]
        if minutes is None:
            return "none recorded"
        if minutes < 90:
            from .words import minutes_ago  # the one rounding: down (block 35, 7c)
            return minutes_ago(minutes)
        if minutes < 48 * 60:
            return f"{minutes / 60:.1f} h ago"
        return f"{minutes / 1440:.1f} days ago"

    line = (f"market data: prices {fmt(ages['prices_minutes'])}, full depth {fmt(ages['listings_minutes'])}, "
            f"fast-lane depth {fmt(ages['watch_minutes'])}, gem rate {fmt(ages.get('exchange_minutes'))}"
            + (f", game build {ages['game_build']}" if ages.get("game_build") else ""))
    if "account_minutes" in ages:
        line += f"\n  account data: holdings {fmt(ages['holdings_minutes'])}, characters and wallet {fmt(ages['account_minutes'])}"
    else:
        line += "\n  account data: none recorded (the recorder's holdings job needs a key with account, inventories and characters)"
    if graph.currency_rates is not None:
        line += f"\n  currency rates: derived {fmt(graph.currency_rates.age_minutes())}"
    return line


def _print_steps(steps, indent: int = 0) -> None:  # type: ignore[no-untyped-def]
    for step in steps:
        pad = "       " + "   " * indent
        total = format_gold(step.total)
        each = f" ({format_gold(step.unit_price)} each)" if step.unit_price is not None and step.shortfall > 1 else ""
        flag = "" if step.confidence == "confirmed" else f"  [{step.confidence}]"
        if step.blocked:
            flag += "  [BLOCKED]"
        have = f" (have {step.have:,})" if step.have else ""
        opp = f" +{format_gold(step.opportunity)} of yours used up" if step.opportunity else ""
        print(f"{pad}{step.kind:12} {step.quantity:>9,}  {step.name:<34} {total:>16}{each}{have}{opp}{flag}")
        if step.owned_opportunity and indent == 0:
            found = re.search(r"if (sold|vendored|opened|redeemed at a vendor|used|salvaged|crafted into something that sells"
                              r"|forged into something that sells|realised)", step.note or "")
            print(f"{pad}{'':12} {'':>9}  the {step.have:,} already owned: worth about "
                  f"{format_gold(step.owned_opportunity)} {found.group(0) if found else 'if sold'} instead")
        if step.note:
            print(f"{pad}{'':12} {'':>9}  {step.note}")
        if step.where:
            print(f"{pad}{'':12} {'':>9}  where: {step.where}")
        if step.blocked:
            print(f"{pad}{'':12} {'':>9}  blocked: {step.blocked}")
        if step.children:
            _print_steps(step.children, indent + 1)


def cmd_value(args: argparse.Namespace) -> int:
    _, graph = _graph(args)
    try:
        item, chosen = graph.find(args.item)
    except LookupError_ as exc:
        print(f"{BAD} {exc}")
        return 1
    result = graph.value(item, args.qty)
    print(f"{item.name} (id {item.id}, {item.rarity} {item.type})  x {result.quantity:,}")
    if chosen:
        print(f"  {chosen}")
    print(f"  {_freshness_line(graph)}")
    print()
    mark = OK if result.confidence == "confirmed" else INFO
    print(f"{mark} Realisable now: {format_gold(result.total)}"
          + (f"  ({format_gold(result.per_unit)} each)" if result.per_unit is not None and result.quantity > 1 else "")
          + ("  (opened)" if result.method == "open" else "  (redeemed at a vendor)" if result.method == "redeem"
             else "  (salvaged)" if result.method == "salvage" else "  (used)" if result.method == "use" else "")
          + (f"  [{result.confidence}]" if result.confidence != "confirmed" else ""))
    print(f"       {result.recommendation}")
    if result.owned_note:
        print(f"       {result.owned_note}")
    if result.opened is not None:
        opened = result.opened
        print(f"       contents per opening ({opened.source}):")
        shown = 0
        for line in opened.lines:
            if line.total is None:
                continue
            each = line.total / opened.openings
            print(f"         {format_gold(each):>12}  {line.name}  - {line.note}")
            shown += 1
            if shown >= 12:
                rest = sum(1 for l in opened.lines if l.total is not None) - shown
                if rest > 0:
                    print(f"         {'':>12}  ... and {counted(rest, 'more priced line')}")
                break
        for text in opened.in_kind:
            print(f"         in kind: {text}")
        for text in opened.unpriced:
            print(f"         not priced: {text}")
        for step in opened.key_steps:
            print(f"         needs: {step.quantity:,} {step.name} - {step.note}")
        for text in opened.notes:
            print(f"         note: {text}")
    print()
    _print_steps(result.steps)
    if result.salvage_held is not None:
        print(f"       with a kit you hold: {format_gold(result.salvage_held.total)}"
              + (f" ({format_gold(result.salvage_held.unit_price)} each)" if result.salvage_held.unit_price and result.quantity > 1 else "")
              + f" - {result.salvage_held.note}")
    if result.alternatives:
        print("       instead:")
        _print_steps(result.alternatives, 1)
    if result.book is not None:
        print()
        print(f"       order book: best buy {format_gold(result.book.best_buy)} ({result.book.demand:,} wanted), "
              f"lowest sell {format_gold(result.book.best_sell)} ({result.book.supply:,} listed); "
              f"depth from the {'fast lane' if result.book.snapshot == 'listings-watch' else 'hourly full sweep'}")
    for note in result.notes:
        print(f"       note: {note}")
    return 0


def cmd_cost(args: argparse.Namespace) -> int:
    _, graph = _graph(args)
    try:
        item, chosen = graph.find(args.item)
    except LookupError_ as exc:
        print(f"{BAD} {exc}")
        return 1
    result = graph.cost(item, args.qty)
    print(f"{item.name} (id {item.id}, {item.rarity} {item.type})  x {result.quantity:,}")
    if chosen:
        print(f"  {chosen}")
    print(f"  {_freshness_line(graph)}")
    print()
    labels = {"tp_buy": "Buy on the trading post", "craft": "Craft it", "unknown": "No known route",
              "owned": "You already have it", "forge": "Mystic Forge", "vendor_buy": "Buy from a vendor",
              "open": "Open containers", "salvage": "Salvage for it"}
    mark = OK if result.confidence in ("confirmed", "curated") and not result.blocked else INFO
    shortfall = result.quantity - result.have
    headline = f"{mark} Cheapest known: {labels.get(result.method, result.method)} - {format_gold(result.total)} in gold"
    if result.method == "owned":
        headline = f"{mark} Cheapest known: {labels['owned']}"
    elif result.pays_for_itself:
        headline = (f"{mark} Cheapest known: {labels.get(result.method, result.method)} - pays for itself: this route returns "
                    f"about {format_gold(-(result.economic or 0))} more than it costs, and the {item.name} come with it "
                    f"({format_gold(result.total)} in gold, {format_gold(result.opportunity)} of yours used up, "
                    f"{format_gold(result.recovered)} back)")
    elif result.opportunity or result.recovered:
        if result.opportunity:
            headline += f"; uses up things of yours worth about {format_gold(result.opportunity)}"
        if result.recovered:
            headline += f"; gets back materials worth about {format_gold(result.recovered)}"
        headline += f"  (true cost about {format_gold(result.economic)})"
    elif result.opportunity_unknown:
        headline += "; uses up something of yours whose value is unknown"
    if result.per_unit is not None and shortfall > 1 and result.total:
        headline += f"  ({format_gold(result.per_unit)} each in gold)"
    if result.confidence != "confirmed":
        headline += f"  [{result.confidence}]"
    if result.blocked:
        headline += "  [BLOCKED]"
    print(headline)
    if result.fastest is not None:
        labels_fast = {"tp_buy": "buy on the trading post", "craft": "craft", "forge": "Mystic Forge",
                       "vendor_buy": "buy from a vendor", "open": "open containers", "salvage": "salvage for it"}
        extra = (f"about {format_gold(result.fastest.extra)} more" if result.fastest.extra and result.fastest.extra > 0
                 else "no extra cost" if not result.fastest.extra else f"about {format_gold(-result.fastest.extra)} less")
        print(f"       Fastest: {labels_fast.get(result.fastest.step.kind, result.fastest.step.kind)}, "
              f"{result.fastest.describe_time}, {extra}")
    if result.have:
        owned = f"you already have {result.have:,} of the {result.quantity:,}"
        if result.owned_unsellable:
            owned += " (they cannot be sold, so keeping them gives nothing up)"
        elif result.owned_opportunity:
            owned += f" (worth about {format_gold(result.owned_opportunity)} {result.owned_verb} instead)"
        if shortfall:
            owned += f"; the figures above are for obtaining the other {shortfall:,}"
        print(f"       {owned}")
    buy_alt = next((a for a in result.alternatives if a.kind == "tp_buy" and a.total is not None), None)
    if buy_alt is not None and result.method != "tp_buy":
        print(f"       buying it outright instead would cost {format_gold(buy_alt.total)}")
    if result.craft_time_ms:
        print(f"       active crafting time about {result.craft_time_ms / 60000:.1f} minutes")
    if result.gated_days:
        print(f"       daily-limited crafts along the way: at least {counted(result.gated_days, 'day')}, set by {result.gated_by}")
    if result.blocked:
        print(f"       blocked: {result.blocked}")
    print()
    _print_steps(result.steps)
    if result.alternatives:
        print()
        print("       instead:")
        _print_steps(result.alternatives, indent=1)
    for note in result.notes:
        print(f"       note: {note}")
    if result.confidence == "curated":
        print()
        print(f"{INFO} [curated]: this route relies on the vendor/forge database assembled from the wiki, not on ArenaNet's own data.")
    elif result.confidence == "estimated":
        print()
        print(f"{INFO} [estimated]: this route relies on community research (a drop or forge chance), not on published numbers.")
    elif result.confidence != "confirmed":
        print()
        print(f"{INFO} This route is marked [{result.confidence}] - it is not a recommendation until every step is known.")
    return 0


# --------------------------------------------------------------------------- #
# Projects                                                                     #
# --------------------------------------------------------------------------- #

#: What a dependency walk reads.  If any of these is mid-refresh or stale, the
#: walk would be reporting gaps in data that is being replaced as it reads it.
WALK_SOURCES: tuple[str, ...] = (
    "wiki-requirements", "api-items", "api-achievements", "api-minis", "api-skins",
    "wardrobe", "mysticcrafting", "legendaries",
)


def _stale_walk_sources(settings: Settings) -> list[tuple[str, str]]:
    """Which of the sources a walk depends on are not in a state to be read.

    A source is not readable when its status is anything but current, and also
    when a refresh is part-way through writing it: the staging folder is the
    refresh's own workspace, and a file being rebuilt under it is not the file
    the walk thinks it is reading.
    """
    import json as _json

    found: list[tuple[str, str]] = []
    manifest = Path(settings.reference.directory) / "manifest.json"
    entries: dict[str, dict] = {}
    if manifest.is_file():
        try:
            entries = (_json.loads(manifest.read_text(encoding="utf-8")) or {}).get("sources") or {}
        except (OSError, ValueError):
            entries = {}
    for name in WALK_SOURCES:
        entry = entries.get(name)
        staging = Path(settings.reference.directory) / name / "staging"
        if staging.is_dir() and any(staging.iterdir()):
            found.append((name, "a refresh is part-way through writing it"))
            continue
        if entry is None:
            found.append((name, "never loaded"))
            continue
        status = str(entry.get("status") or "")
        if status not in ("current", "ok"):
            found.append((name, status or "in an unknown state"))
    return found


def cmd_projects_dead_ends(args: argparse.Namespace) -> int:
    """Walk every legendary and every collection, and list where the data runs out.

    Proof that the dependency load is complete, not a place where gaps wait to be
    found.  Every goal is walked to the bottom of its tree, every source is asked
    before anything is called a gap, and what is left is ranked by how many goals
    run into it.
    """
    settings, graph = _graph(args)
    stale = _stale_walk_sources(settings)
    if stale and not args.even_if_stale:
        print(f"{BAD} Not walking: {counted(len(stale), 'source')} this depends on "
              f"{agreeing(len(stale), 'is', 'are')} not ready to be read.")
        for name, why in stale:
            print(f"       {name:28} {why}")
        print()
        print("       Refresh them and try again:")
        for name, _ in stale:
            print(f"         python -m compass refresh {name}")
        print("       Or pass --even-if-stale to walk anyway; the report will say which were stale.")
        return 1
    data = RequirementData.load(settings.reference.directory)
    if not data.loaded:
        print(f"{BAD} The wiki requirement facts are not loaded. Run:  python -m compass refresh wiki-requirements")
        return 1
    if stale:
        print(f"{INFO} Walking anyway, as asked. These were not ready: "
              + ", ".join(f"{n} ({w})" for n, w in stale))
        print()
    achievements = {int(r["id"]): r for r in _achievement_rows(settings) if r.get("id") is not None}
    earned = EarnedTable.load(settings.storage.state_directory)
    if not len(earned):
        earned = EarnedTable.seeded()
    print("Reading the sources")
    gw2app = load_gw2app_sources(settings.reference.directory)
    wardrobe = load_wardrobe_sources(settings.reference.directory)
    wiki_ids = load_wiki_item_ids(data)
    print(f"  wiki facts {len(data):,}   gw2.app items {len(gw2app):,}   wardrobe skins {len(wardrobe):,}"
          f"   wiki item ids {len(wiki_ids):,}   earned by playing {len(earned)}")
    index = ProjectIndex(graph, load_minis(settings.reference.directory), data, wardrobe,
                         gw2app=gw2app, earned=earned, wiki_ids=wiki_ids)
    goals = legendary_goals(graph.reference.items) + collection_goals(achievements.values())
    print(f"Walking {len(goals):,} goals: {sum(1 for g in goals if g.kind == 'item'):,} legendary items and "
          f"{sum(1 for g in goals if g.kind == 'collection'):,} collections, each to the bottom of its tree")
    print(f"  against wiki facts pulled {data.pulled_at[:16].replace('T', ' ')}")
    print()
    walks = walk_all(goals, graph=graph, data=data, achievements=achievements, index=index,
                     progress=lambda text: print(f"  {text}"))
    dead = rank_dead_ends(walks)
    complete = sum(1 for w in walks if w.complete)
    steps = sum(len(w.steps) for w in walks)
    print()
    print(f"{OK} {complete:,} of {len(walks):,} goals resolve end to end, over {counted(steps, 'requirement')}.")
    print(f"       {len(walks) - complete:,} run into {counted(len(dead), 'distinct dead end')}.")
    print()
    by_kind: dict[str, int] = {}
    for entry in dead:
        by_kind[entry.kind] = by_kind.get(entry.kind, 0) + 1
    if by_kind:
        print("Dead ends by kind:")
        for kind, count in sorted(by_kind.items(), key=lambda kv: -kv[1]):
            blocked = sum(d.weight for d in dead if d.kind == kind)
            print(f"  {kind:12} {count:>6,} distinct   blocking {counted(blocked, 'goal'):>12} in total")
        print()
    if args.top:
        print(f"The {args.top} worst, by how many goals run into each:")
        print()
        for entry in dead[:args.top]:
            names = sorted(entry.goals)
            shown = ", ".join(names[:3]) + (f", and {len(names) - 3} more" if len(names) > 3 else "")
            print(f"  {counted(entry.weight, 'goal'):>11}  [{entry.kind}] {entry.what[:66]}")
            print(f"           why: {entry.why}")
            print(f"           wanted by: {shown[:110]}")
        print()
    _legendary_cross_check(settings, walks)
    _write_unresolved(settings, dead, _earn_only_steps(walks) | _earn_only_lines(args))
    _report_earned(settings, earned, dead, data=data, wanted=_wanted_by_his_projects(args))
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(
            f"{d.weight}\t{d.kind}\t{d.what}\t{d.why}\t{'; '.join(sorted(d.goals)[:20])}" for d in dead
        ) + "\n", encoding="utf-8")
        print(f"{OK} The whole list, most-blocking first: {path}")
    if args.report:
        written = _write_dead_end_report(Path(args.report), walks, dead, earned, stale=stale)
        print(f"{OK} The list to curate, grouped and readable: {written}")
    return 0


def _write_dead_end_report(path: Path, walks: list, dead: list, earned: "EarnedTable",
                           stale: list[tuple[str, str]] | None = None) -> Path:
    """The list in the shape the owner reads it: grouped by how much it blocks."""
    complete = sum(1 for w in walks if w.complete)
    lines = [
        "GW2 COMPASS - DEPENDENCY DEAD ENDS",
        "=" * 78,
        "",
        "Every legendary of every kind and every collection walked to the bottom of its",
        f"tree: {len(walks):,} goals. {complete:,} resolve end to end. {len(walks) - complete:,} run into one of the",
        f"{len(dead):,} gaps below.",
        "",
        "A gap is something no source could turn into a step: not the wiki, not gw2.app,",
        "not the wardrobe data, not the curated forge and vendor tables, and not the",
        "earned-by-playing table. These are yours to curate.",
        "",
    ]
    if stale:
        lines += ["!! READ THIS FIRST", "-" * 78,
                  "This walk ran against data that was not ready, so the list below is not",
                  "trustworthy. Refresh these and run it again:", ""]
        lines += [f"  {name} - {why}" for name, why in stale]
        lines += [""]
    for title, chosen, note in (
        ("A. BLOCKING SEVERAL GOALS", [d for d in dead if d.weight >= 3], "The ones worth your time first."),
        ("B. BLOCKING ONE OR TWO GOALS", [d for d in dead if d.weight < 3], "The long tail, same shape."),
    ):
        lines += ["", title, "-" * 78, note, f"({counted(len(chosen), 'gap')})", ""]
        for entry in chosen[:60]:
            lines.append(f"  {counted(entry.weight, 'goal'):>9}  [{entry.kind}] {entry.what[:56]}")
            lines.append(f"             why: {entry.why[:70]}")
            lines.append(f"             wanted by: {', '.join(sorted(entry.goals)[:3])[:64]}")
        if len(chosen) > 60:
            lines.append(f"  ... and {len(chosen) - 60:,} more, in the tab-separated file beside this one")
    lines += ["", "EARNED BY PLAYING - CONFIRM AND EXTEND", "-" * 78,
              "Things no item database records because they are earned, not obtained.",
              "Edit the JSON file: set confirmed to true, and fill in the blanks.", ""]
    for row in earned.rows:
        lines.append(f"  [{'confirmed' if row.confirmed else 'NEEDS YOU'}] {row.item}")
        lines.append(f"      activity: {row.activity or '(what earns it?)'}")
        if row.where:
            lines.append(f"      where:    {row.where}")
        if row.hours:
            lines.append(f"      time:     about {row.hours:g} h")
        if row.note:
            lines.append(f"      note:     {row.note}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _earn_only_lines(args: argparse.Namespace) -> set:
    """Every step his own projects resolved only to "go and do something".

    The walk meets items; a plan meets currencies too, and a currency is the
    clearest case of all - thirty facts naming thirty legendary bounties for an
    Elegy Mosaic, and not one of them says which map it is on.  Building the
    active plans costs a minute and is the only way to know which pages his
    projects actually need the wiki's own words for.
    """
    from .projects.plan import EARN

    found: set[str] = set()
    try:
        world = _project_world(args)
        plans, _ = world.plans()
    except Exception as exc:                     # noqa: BLE001 - a gap is an answer
        print(f"{INFO} the plans could not be built for this list ({exc}); "
              f"the walk's own dead ends are still on it")
        return found
    for plan in plans.values():
        for line in plan.lines:
            if line.kind == EARN and line.step:
                found.add(line.step)
    return found


def _earn_only_steps(walks: list) -> set:
    """Steps whose only road is something he has to go and do.

    The structured facts name eighteen legendary bounties for an Elegy Mosaic
    and never say which map they are on; the wiki's own sentence does.  So these
    are pulled with the dead ends and read the same way.
    """
    from .projects.walk import EARNED_REASONS

    found = set()
    for walk in walks:
        for step in walk.steps:
            if step.resolved and any(reason in (step.why or "") for reason in EARNED_REASONS):
                found.add(step.what)
            # A collection part the game gives no instruction for.  The plan
            # opens every collection into its parts, so each one needs a road of
            # its own, and for these the wiki's Acquisition section is the only
            # place one is written down.  Only the parts that name a real item:
            # a part written in prose ("Acquired a Dragonsblood axe.") is an
            # instruction, not a page, and asking the wiki for it asks for
            # nothing.
            elif (str(step.source or "").startswith("a part of")
                  and not step.note and step.item_id is not None):
                found.add(step.what)
    return found


def _write_unresolved(settings: Settings, dead: list, earned_only: set | None = None) -> None:
    """Every dead end this walk found, for whoever wants to go and ask about it.

    The wiki-acquisition source reads this: the things no structured road
    explains are exactly the pages whose Acquisition prose is worth having.
    """
    from .sources.wiki_acquisition import UNRESOLVED_FILENAME

    earned_only = earned_only or set()
    path = Path(settings.storage.state_directory) / "projects" / UNRESOLVED_FILENAME
    payload = {
        "what": ("What the dependency walk could not resolve, and what it could only resolve to "
                 "an event or a chest. Both are pages where the wiki's own words say what the "
                 "structured facts cannot. Written by 'projects dead-ends'."),
        "written_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat(),
        "unresolved": [{"what": d.what, "kind": d.kind, "goals": d.weight, "why": d.why}
                       for d in dead],
        "earned": sorted(earned_only),
    }
    write_json_atomically(path, payload)


def _legendary_cross_check(settings: Settings, walks: list) -> None:
    """Did the goal list actually cover every legendary of every kind?"""
    published = load_legendaries(settings.reference.directory)
    if not published:
        print(f"{INFO} The legendary list has not been built yet, so the goal list was not cross-checked. "
              f"Run:  python -m compass refresh legendaries")
        return
    visited = {w.goal.item_id for w in walks if w.goal.item_id is not None}
    missed = [r for r in published if int(r["id"]) not in visited]
    print(f"Cross-check against the list of {len(published):,} legendaries:")
    if not missed:
        print(f"  {OK} every one of them was walked.")
        return
    kinds: dict[str, int] = {}
    for row in missed:
        kinds[str(row.get("type"))] = kinds.get(str(row.get("type")), 0) + 1
    print(f"  {len(missed):,} were not walked - a defect in the goal list, not a gap in the data:")
    print("    by kind: " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))
    for row in missed[:10]:
        print(f"    {row['id']:>7}  {str(row.get('name'))[:40]:40} {row.get('type')}"
              + (f" gen {row.get('generation')}" if row.get("generation") else ""))
    if len(missed) > 10:
        print(f"    ... and {len(missed) - 10} more")


def _wanted_by_his_projects(args: argparse.Namespace) -> set[str]:
    """Everything the active plans are actually waiting on, by name."""
    try:
        world = _project_world(args)
        plans, _ = world.plans()
    except Exception:                            # noqa: BLE001 - a gap is an answer
        return set()
    return {line.step for plan in plans.values() for line in plan.lines
            if line.state != "DONE"}


def _report_earned(settings: Settings, earned: "EarnedTable", dead: list,
                   data: Any = None, wanted: set[str] | None = None) -> None:
    """The curated table, brought in line with what this walk found.

    Rows the owner wrote or confirmed stay.  Rows the walk added itself last only
    as long as the gap behind them, so a run against a bad dataset cannot leave
    its guesses in the file for good.
    """
    still_missing = [d.what for d in dead if d.kind == "item" and d.weight >= 3]
    added, dropped = earned.refresh_from_walk(still_missing)
    # A thing the wiki marks Historical, Discontinued or Unimplemented is not
    # something to go and earn; it is gone, and the out-of-the-game rule owns it.
    gone = []
    if data is not None:
        gone = [row for row in earned.rows if not row.confirmed and data.gone(row.item)]
        for row in gone:
            earned.rows.remove(row)
    # Whatever the wiki says in prose goes into the note of a row nobody has
    # filled in, so that when he opens the file to confirm one, the wiki's own
    # answer is already sitting there.
    said = load_acquisition_text(settings.reference.directory)
    filled = 0
    for row in earned.rows:
        sentence = said.get(row.item)
        if sentence and not row.activity and sentence not in (row.note or ""):
            row.note = f"The wiki's Acquisition section says: {sentence}"
            filled += 1
    # His own projects first: these are the rows an answer actually unblocks.
    wanted = wanted or set()
    earned.rows.sort(key=lambda r: (r.item not in wanted, r.item))
    path = earned.save(settings.storage.state_directory)
    if gone:
        print(f"{INFO} earned-by-playing: {counted(len(gone), 'row')} dropped - the wiki says "
              f"{agreeing(len(gone), 'it is', 'they are')} no "
              f"longer in the game: " + ", ".join(r.item for r in gone[:4])
              + (f" and {len(gone) - 4} more" if len(gone) > 4 else ""))
    if filled:
        print(f"{INFO} earned-by-playing: the wiki's own sentence added to {counted(filled, 'row')} "
              f"nobody has filled in yet.")
    if added or dropped:
        print(f"{INFO} earned-by-playing: {counted(added, 'row')} added, {dropped} no longer needed and removed.")
    unconfirmed = [r for r in earned.rows if not r.confirmed]
    print()
    needed = [r for r in earned.rows if r.item in wanted]
    print(f"Earned by playing - {counted(len(earned), 'row')}, {len(earned.confirmed)} confirmed"
          + (f"; the first {len(needed)} are what your projects are waiting on" if needed else "")
          + ":")
    for row in earned.rows:
        mark = "confirmed" if row.confirmed else "NEEDS YOU"
        if row.item not in wanted:
            mark += ", optional"
        print(f"  [{mark}] {row.item[:34]:34} {row.activity or '(what earns it?)'}")
        if row.where or row.hours:
            print(f"             {row.where}" + (f"  about {row.hours:g} h" if row.hours else ""))
        if row.note:
            print(f"             {row.note[:130]}")
    if unconfirmed:
        print(f"  Edit {path} to confirm these and fill in the blanks.")


def _achievement_rows(settings: Settings) -> list[dict[str, Any]]:
    path = Path(settings.reference.directory) / "api-achievements" / "achievements.jsonl"
    return [r for r in read_reference_rows(path)] if path.is_file() else []


# --------------------------------------------------------------------------- #
# The item screen and the manual ledger                                       #
# --------------------------------------------------------------------------- #

def _manual_ledger_path(settings: Settings) -> Path:
    return Path(settings.storage.state_directory) / "ledger" / "manual.jsonl"


def _ledger(settings: Settings) -> Ledger:
    return Ledger.load(settings.storage.directory, _manual_ledger_path(settings))


def parse_money(text: str) -> int:
    """``"24s 50c"``, ``"1g 2s 3c"``, ``"1g"`` or a bare number of copper -> copper."""
    raw = text.strip().lower().replace(",", "")
    if not raw:
        raise ValueError("no price given")
    if raw.isdigit():
        return int(raw)
    total = 0
    matched = False
    for amount, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([gsc])", raw):
        matched = True
        total += float(amount) * {"g": 10_000, "s": 100, "c": 1}[unit]
    if not matched or re.sub(r"(\d+(?:\.\d+)?)\s*([gsc])\s*", "", raw):
        raise ValueError(f"'{text}' is not a price - write it like 24s 50c, 1g 2s, or a number of copper")
    return int(round(total))


def _seen_today(settings: Settings) -> dict:
    """What the drop feed saw today.  A courtesy on top of the account's reads:
    an archive that cannot be reached is no drops seen, never a failure."""
    from .blackbox import Archive
    from .drops import seen_today

    try:
        return seen_today(Archive(settings.drops.archive_path), settings.storage.directory)
    except Exception:                                # noqa: BLE001 - the plans do not depend on it
        return {}


def _project_world(args: argparse.Namespace):
    """Everything a plan is built from, loaded once.

    The cost model alone cannot see a collection, a story chapter or a mastery,
    so the requirement facts, the achievements and the wiki's own acquisition
    sentences are loaded here and handed to every plan.
    """
    settings, graph = _graph(args)
    store = ProjectStore.load(settings.storage.state_directory)
    earned = EarnedTable.load(settings.storage.state_directory)
    data = RequirementData.load(settings.reference.directory)
    achievements = {int(r["id"]): r for r in _achievement_rows(settings) if r.get("id") is not None}
    index = ProjectIndex(graph, minis=load_minis(settings.reference.directory),
                         requirements=data,
                         wardrobe=load_wardrobe_sources(settings.reference.directory),
                         gw2app=load_gw2app_sources(settings.reference.directory),
                         earned=earned,
                         wiki_ids=load_wiki_item_ids(data))
    text = load_acquisition_text(settings.reference.directory)
    path = Path(settings.reference.directory) / "api-masteries" / "masteries.jsonl"
    masteries = ({int(r["id"]): r for r in read_reference_rows(path) if r.get("id") is not None}
                 if path.is_file() else {})
    return ProjectWorld(settings, graph, store, earned, data, achievements, index, text, masteries,
                        load_events(settings.reference.directory),
                        load_event_facts(settings.reference.directory),
                        _seen_today(settings))


@dataclass
class ProjectWorld:
    """What every project command needs, gathered once."""

    settings: Settings
    graph: Graph
    store: ProjectStore
    earned: EarnedTable
    data: RequirementData
    achievements: dict
    index: Any
    acquisition_text: dict
    masteries: dict
    #: The meta-event schedule, so a line that waits for a clock says when.
    events: dict
    #: How each event starts, read off its own wiki page.
    event_facts: dict
    #: What Black Box's feed has seen drop today, by item id.
    seen: dict

    @property
    def everywhere(self):
        """Every source on disk, asked in one place (block 11, section 1)."""
        from .everywhere import Everywhere

        found = getattr(self, "_everywhere", None)
        if found is None:
            found = Everywhere(reference_dir=self.settings.reference.directory,
                               state_dir=self.settings.storage.state_directory, graph=self.graph,
                               data=self.data, achievements=self.achievements,
                               curated=getattr(self.graph, "curated", None),
                               recipes=getattr(self.graph, "yours", None),
                               account=getattr(self.graph, "account", None))
            object.__setattr__(self, "_everywhere", found)
        return found

    def plans(self, *, rates_kept: Iterable[int] = ()):
        """Every plan, built on rates priced from the newest prices.

        ``rates_kept``: currencies whose rate in the graph is taken as it stands.
        Only the commit check passes it, for rates it priced a few commits ago
        (tools/plan_check.py); nothing a person runs does.
        """
        def make():
            from .recipes import forged_at

            return plan_all(self.store, graph=self.graph, earned=self.earned, data=self.data,
                            everywhere=self.everywhere,
                            achievements=self.achievements, index=self.index,
                            acquisition_text=self.acquisition_text, masteries=self.masteries,
                            events=self.events, event_facts=self.event_facts, seen=self.seen,
                            forged=forged_at(self.settings.storage.state_directory))

        found = make()
        # What these routes pay in, worked out the way a Get more walk works it
        # out, and the plans built again on the answer.  Typed at a prompt there
        # is nobody to show a half-priced plan to, so this waits: without it a
        # machine with no rates file printed "every route on record runs through
        # something out of the game", which was never true of Conflux.
        from .graph.factory import price_what_the_plans_spend

        if price_what_the_plans_spend(self.settings, self.graph, found[0].values(), kept=rates_kept)[1]:
            found = make()
        # Which events these plans named, so the wiki source knows which pages
        # are worth reading.  Written wherever the plans are built, so the list
        # is never out of step with them.
        try:
            write_named(self.settings.storage.state_directory,
                        {name for plan in found[0].values() for name in plan.events_named})
        except OSError:                              # a list of names is a courtesy
            pass
        # A goal already in the account finishes its project, and that belongs in
        # the file rather than only in this run.
        if self.store.finished:
            self.store.save(self.settings.storage.state_directory)
        return found


def cmd_projects_list(args: argparse.Namespace) -> int:
    """Every project, in the order they are served."""
    world = _project_world(args)
    settings, graph, store, earned = world.settings, world.graph, world.store, world.earned
    if not len(store):
        print(f"{INFO} No projects yet.  Add one with: python -m compass projects add \"Aurora\"")
        return 0
    plans, reservations = world.plans()
    print(f"{counted(len(store.active), 'project')}, in the order "
          f"{agreeing(len(store.active), 'it is', 'they are')} served")
    print()
    for position, project in enumerate(store.active, start=1):
        plan = plans.get(project.name)
        summary = plan.summary if plan else None
        done = f"{summary.steps_done} of {summary.steps_total} steps" if summary else "not planned"
        spend = summary.spend_text() if summary else ""
        print(f"  {position}. {project.describe()}  [{project.priority}]  {done}"
              + (f", {spend} left to spend" if spend and spend != "not priced" else ""))
        if project.pinned:
            print(f"       pinned: " + ", ".join(f"{n} x {c:,}" for n, c in project.pinned.items()))
    for project in store.finished:
        from .screens.projects import his_day

        print(f"  Done: {project.name}  (finished {his_day(project.done_at)})")
    shared = overlaps(plans, reservations, owned=what_he_holds(world.graph))
    if shared:
        print()
        print("Shared work")
        for overlap in shared[:3]:
            print(f"  {overlap.sentence()}")
        print(f"  {RULE}")
    return 0


def cmd_projects_add(args: argparse.Namespace) -> int:
    """Add a project.  Everything that matches is listed; nothing is guessed."""
    world = _project_world(args)
    settings, graph, store = world.settings, world.graph, world.store
    # Collections and achievements are their own file, not part of the item
    # data, so the menu reads both and lists them together.
    found = project_matches(args.goal, items=graph.reference.items, achievements=world.achievements)
    if not found:
        print(f"{BAD} Nothing on your account's data matches \"{args.goal}\".")
        return 1
    if args.id:
        # Two things can share a name exactly - there is a legendary Bolt and a
        # container called Bolt - so the id settles it.
        found = [m for m in found if args.id in (m.get("item_id"), m.get("achievement_id"))]
        if not found:
            print(f"{BAD} Nothing matching \"{args.goal}\" has the id {args.id}.")
            return 1
    exact = [m for m in found if m["exact"]]
    if len(found) > 1 and len(exact) != 1:
        print(f"{INFO} {len(found)} things match \"{args.goal}\".  Name one of these exactly:")
        for match in found:
            extra = f"{match['rarity']} {match['type']}".strip()
            print(f"  {match['name']}  ({extra}, id {match.get('item_id') or match.get('achievement_id')})")
        return 1
    match = exact[0] if exact else found[0]
    project = Project(name=match["name"], kind=match["kind"], quantity=max(1, args.qty),
                      item_id=match.get("item_id"), achievement_id=match.get("achievement_id"))
    if args.priority:
        project.priority = args.priority
    made = store.add(project)
    store.save(settings.storage.state_directory)
    print(f"{OK} {made.describe()} added at {made.priority}.")
    return 0


def cmd_projects_remove(args: argparse.Namespace) -> int:
    world = _project_world(args)
    settings, store = world.settings, world.store
    if not store.remove(args.name):
        print(f"{BAD} There is no project called \"{args.name}\".")
        return 1
    store.save(settings.storage.state_directory)
    print(f"{OK} {args.name} removed.")
    return 0


def cmd_projects_priority(args: argparse.Namespace) -> int:
    world = _project_world(args)
    settings, store = world.settings, world.store
    if not store.set_priority(args.name, args.priority):
        print(f"{BAD} There is no project called \"{args.name}\", or {args.priority} is not a priority.")
        return 1
    store.save(settings.storage.state_directory)
    print(f"{OK} {args.name} is now {args.priority}.")
    return 0


def cmd_projects_do_next(args: argparse.Namespace) -> int:
    """Print the Command Center's Do next panel as text.

    The Projects tab and this panel share the plan's words, and a change to one
    can silently change the other: an earn line read "Earn not priced: it is
    earned, not bought" for a day because only the plan was re-read.  So the
    pre-commit hook prints this beside the three plans it already prints, and a
    commit that moves one screen shows the other before it can land.
    """
    from .screens.command import print_do_next

    world = _project_world(args)
    plans, _ = world.plans()
    print(print_do_next(world.store, plans, world.graph.account))
    return 0


def cmd_projects_plan(args: argparse.Namespace) -> int:
    """Print one project's plan as text: the same columns the screen shows."""
    world = _project_world(args)
    store = world.store
    project = store.get(args.name)
    if project is None:
        names = ", ".join(p.name for p in store) or "none yet"
        print(f"{BAD} There is no project called \"{args.name}\".  You have: {names}")
        return 1
    plans, _ = world.plans()
    plan = plans.get(project.name)
    if plan is None:
        print(f"{BAD} {project.name} could not be planned.")
        return 1
    print(print_plan(plan))
    if args.out:
        Path(args.out).write_text(print_plan(plan) + "\n", encoding="utf-8")
        print()
        print(f"{OK} written to {args.out}")
    return 0


def _the_copy_for_check(settings: Settings) -> bool:
    """check on a viewer reads its local copy: brought up to date from the NAS first,
    unless another Compass program on this PC is doing that; False when there is no
    copy to check."""
    from .local_copy import CopyKeeper, copy_ready, copy_time, read_record

    keeper = CopyKeeper(settings, log=get_logger("check"))
    try:
        said = keeper.run_once()
    finally:
        keeper.stop()
    record = read_record(settings)
    last = copy_time(record)
    clock = _dt.datetime.fromisoformat(last).astimezone().strftime("%H:%M") if last else "never"
    if not said:
        print(f"{OK} local copy: another Compass program on this PC keeps it; refreshed from the NAS at {clock}")
    elif said.get("landed"):
        print(f"{OK} local copy: refreshed from the NAS at {clock} ({counted(said.get('copied', 0), 'file')} copied)")
    else:
        print(f"{INFO} local copy: {said.get('problem')}")
    if not copy_ready(record):
        print(f"{BAD} this PC has no copy of the recording PC's data to check yet.")
        return False
    print()
    return True


def cmd_merge(args: argparse.Namespace) -> int:
    """One pass of the merge job: what the other PCs wrote down, folded into his files.

    The recorder does this once a minute on its own; this runs the same pass by hand,
    and prints what it merged.  It refuses on a PC that only views.
    """
    from . import records
    from .peers import PeerMerge

    settings = load_settings(args.config)
    configure_logging(replace(settings.logging, console=not getattr(args, "quiet", False)),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(role="merge"))
    records.use(settings)
    records.give_ids(settings, log=get_logger("merge"))
    merge = PeerMerge(settings, log=get_logger("merge"))
    said = merge.look()
    for machine, row in (said.get("machines") or {}).items():
        print(f"{OK} {machine}: {counted(row.get('lines', 0), 'line')} read, {row.get('applied', 0)} merged, "
              f"{row.get('skipped', 0)} already here or skipped (up to seq {row.get('seq')})")
    if not said.get("machines"):
        print(f"{OK} nothing waiting from another PC.")
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    """One pass of the publisher: every part of the mirror, brought up to date.

    The recorder, the puller and the refresh job publish their own parts as they work;
    this runs one pass of all of them by hand, for a scratch mirror in a test.
    """
    from .published_parts import (WrittenPages, puller_parts, recorder_parts, refresh_parts,
                                  start_publishing)

    settings = load_settings(args.config)
    configure_logging(replace(settings.logging, console=not getattr(args, "quiet", False)),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(role="publish"))
    from .publish import Publisher, published_root
    from .viewer import is_viewer

    log = get_logger("publish")
    root = published_root(settings)
    if root is None or is_viewer(settings):
        print(f"{BAD} publishing is off in these settings (storage.published_directory is empty).")
        return 1
    written = WrittenPages(Path(settings.reference.directory))
    done = 0
    # One part at a time, in this thread: a publish by hand is finished when it says so.
    for program, parts in (("recorder", recorder_parts(settings)), ("refresh", refresh_parts(settings)),
                           ("puller", puller_parts(settings, written))):
        publisher = Publisher(root, Path(settings.storage.state_directory) / {
            "recorder": "market", "refresh": "refresh", "puller": "gw2app"}[program], program=program, log=log)
        for part in parts:
            state = publisher.publish(part)
            done += 1
            print(f"{OK} {part.name}: {state.state}, {counted(state.files, 'file')}, {state.copied:,} copied")
    print(f"{OK} published {counted(done, 'part')} to {settings.storage.published_directory}.")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Every data contract, and every golden question, against the data in use.

    The contracts say what each dataset must contain; the questions ask what the
    data is actually for.  Counts can hold while an answer quietly changes - the
    acquisition pull kept its row count exactly while being filed under the wrong
    page - so both are asked, and both have to pass.
    """
    from .contracts import ask_all, load_contracts, load_questions, measure
    from .graph.factory import build_graph
    from .projects import RequirementData

    # The copy first, and the reference store after it: a store built while the copy was
    # still filling read 29 datasets as empty and failed with 17 attentions (block 2's
    # verification), and passed two minutes later with no file changed.
    settings = load_settings(args.config)
    from .local_copy import reads_copy

    if reads_copy(settings) and not _the_copy_for_check(settings):
        return 1
    settings, store = _load(args)
    rows = {row["source"]: row for row in store.status_rows()}

    # No part of his API key in any tracked file (block 15, section 1a).  Read
    # from his own settings at this moment, never printed; a hit names the file
    # and the line.  Where nothing can be compared, it says so and passes.
    from .keyguard import guard as key_guard

    clean, said = key_guard(args.config)
    print(f"{OK if clean else BAD} {said}")
    print()

    print("Data contracts")
    contracts = load_contracts()
    bad = 0 if clean else 1
    for name in sorted(contracts):
        contract = contracts[name]
        counts = measure(contract, rows=rows, reference_dir=settings.reference.directory,
                         state_dir=settings.storage.state_directory,
                         archive_path=settings.drops.archive_path,
                         market_dir=Path(settings.storage.directory) / "market", settings=settings)
        row = rows.get(name) or {}
        line = _contract_line(name, counts, row.get("fetched_at") or "",
                              settings.reference.directory, older_code=row.get("due_reason") == "builder changed")
        if name == "legendaries":
            # Its counts are the manifest's; the file itself is checked too, row
            # by row and against the hash the manifest adopted.
            from .sources.legendaries import read_legendaries

            _, problem = read_legendaries(settings.reference.directory)
            if problem:
                line = f"contract NOT satisfied - {problem}"
        mark, line = contract_verdict(name, counts, line, settings.reference.directory)
        if name == "nas-keeper" and not str(getattr(settings.storage, "keeper_directory", "") or "").strip():
            # No keeper folder named in the settings (block 36, section 5; the check of cef1e4f, Finding 15): nothing
            # is kept on the NAS - not satisfied, and said so, never a quiet empty count.
            from .everywhere import KEEPER_NONE_NAMED_CHECK

            mark, line = BAD, KEEPER_NONE_NAMED_CHECK
        if name == "book-levels" and counts:
            # Block 18, section 2: how many books were held to their levels, and
            # the files from before the cut, on which it is silent.
            books, before = int(counts.get("books", 0)), int(counts.get("files recorded before block 18", 0))
            line = f"{line} · {books:,} books held to their top levels" + (
                f" · silent on {before} of the newest book files: recorded whole, before block 18" if before else "")
        if name == "drops-record" and counts:
            # Counted as events, not lines (block 17, section 5).
            line = (f"{line} · {int(counts.get('events', 0)):,} events in "
                    f"{int(counts.get('lines', 0)):,} lines")
        if name == "nas-keeper" and counts:
            # The keeper's manifest on the NAS archive (block 34, section 12).
            line = (f"{line} · {int(counts.get('files', 0)):,} files, "
                    f"{int(counts.get('bytes', 0)) / 1_000_000:,.1f} MB kept, of {int(counts.get('kinds', 0))} kinds")
        if name == "karma-record" and counts:
            # Its lines and its days (block DR1, section 1).
            line = (f"{line} · {int(counts.get('lines', 0)):,} lines in {int(counts.get('days', 0)):,} "
                    f"day files, {int(counts.get('add-on lines', 0)):,} of them the add-on's")
            # A line taken twice is judged against what the PC sent (block 58, section 1); where its copy is gone, the
            # master judges by taken_at (block 59, section 1), and the line says so.
            from .karma.record import judged_words as karma_judged_words

            line = f"{line} · {karma_judged_words(counts)}"
        bad += 0 if mark is OK else 1
        print(f"{mark} {name}: {line}")
    print()

    print("Golden questions")
    print(f"       loading the data they ask about; this takes a minute")
    graph = build_graph(settings)
    data = RequirementData.load(settings.reference.directory)
    masteries = {}
    path = Path(settings.reference.directory) / "api-masteries" / "masteries.jsonl"
    if path.is_file():
        masteries = {int(r["id"]): r for r in read_reference_rows(path) if r.get("id") is not None}
    # A question about a plan needs what a plan is built from, not only the facts.
    achievements = {int(r["id"]): r for r in _achievement_rows(settings) if r.get("id") is not None}
    earned = EarnedTable.load(settings.storage.state_directory)
    world = {"requirements": data, "graph": graph, "masteries": masteries,
             # So a question that builds a plan can work out what that plan pays
             # in, on demand, the way every other reader of the rates does.
             # Without it, a machine whose rates file had never been made
             # answered three of these questions wrongly.
             "settings": settings,
             # Where the adopted copies live: the questions about a source read
             # that source's own file, which is the only way to ask whether its
             # rows still mean what they meant.
             "reference_dir": settings.reference.directory,
             "state_dir": settings.storage.state_directory,
             # Black Box's archive, which Compass reads and never writes.
             "archive_path": settings.drops.archive_path,
             "account": AccountState.for_this_pc(settings),
             "achievements": achievements, "earned": earned,
             "acquisition_text": load_acquisition_text(settings.reference.directory),
             "index": ProjectIndex(graph, minis=load_minis(settings.reference.directory),
                                   requirements=data,
                                   wardrobe=load_wardrobe_sources(settings.reference.directory),
                                   gw2app=load_gw2app_sources(settings.reference.directory),
                                   earned=earned,
                                   wiki_ids=load_wiki_item_ids(data))}
    answers = ask_all(world, include_pending=True)
    passed = 0
    for answer in answers:
        mark = OK if answer.ok else (INFO if answer.state == "waiting" else BAD)
        passed += 1 if answer.ok else 0
        bad += 0 if answer.ok else 1
        print(f"{mark} {answer.question.id}: {answer.question.asks}")
        print(f"       wants: {answer.question.answer}")
        print(f"       got:   {answer.got or answer.skipped}")
        if answer.question.disagrees_with_the_brief:
            print(f"       note:  {answer.question.disagrees_with_the_brief}")
    print()
    print(check_summary(len(contracts), passed, len(answers), bad))
    return 0 if not bad else 1


def check_summary(contracts: int, passed: int, questions: int, bad: int) -> str:
    """check's last line: "[ ok ] 32 contracts, 52 of 52 questions answered as written down.", and with any that
    failed "[fail] ...  1 needs attention." / "2 need attention." - the verb agreeing with the count (block 37,
    section 5; the check of f5bae75, Finding 7: it said "1 need" and "2 needs")."""
    said = (f"{OK if not bad else BAD} {counted(contracts, 'contract')}, {passed} of {counted(questions, 'question')} "
            f"answered as written down.")
    return said if not bad else f"{said}  {bad:,} {agreeing(bad, 'needs', 'need')} attention."


def contract_verdict(name: str, counts: dict, line: str,
                     reference_dir: str | Path = "") -> tuple[str, str]:
    """The mark and the words for one contract line of ``check``.

    earned-by-playing is a file he fills in himself: on a new PC's first check
    there is nothing in it yet, and that is "no data yet", not a fault to fail the
    check on - it failed on every empty state until 16 September.

    A dataset that has never been pulled on this PC reads the same way (block
    11, section 4): the four wiki loads are written before the refresh job has
    ever run them, and a contract for something nobody has fetched yet is not a
    fault of the data.  Only where the folder HOLDS something and the store
    still counts nothing is there anything to look at - that is a dataset put
    there by hand, or one whose adoption went wrong.
    """
    if name == "earned-by-playing" and not counts:
        return OK, "no data yet: nothing has been written down as earned by playing on this PC"
    if not counts and reference_dir:
        folder = Path(reference_dir) / name
        if not folder.is_dir() or not any(folder.iterdir()):
            return OK, "no data yet: it has not been pulled on this PC"
    return (OK if line.startswith("contract satisfied") else INFO if "not checked" in line else BAD), line


def _reservations_for(args: argparse.Namespace, settings: Settings, graph: Graph) -> Any:
    """Who is holding what, for the item screen's committed-and-free.

    Only when there are projects to plan: an item screen must not pay for a
    cost walk of every project when the answer would be "nothing".  Where the
    plans cannot be built, the screen says so rather than showing a zero, which
    would make a sale look safe when nothing has checked.
    """
    store = ProjectStore.load(settings.storage.state_directory)
    if not store.active:
        from .projects import Reservations
        return Reservations()
    try:
        world = ProjectWorld(settings, graph, store,
                             EarnedTable.load(settings.storage.state_directory),
                             RequirementData.load(settings.reference.directory),
                             {int(r["id"]): r for r in _achievement_rows(settings) if r.get("id") is not None},
                             None, {}, {})
        return world.plans()[1]
    except Exception as exc:                      # noqa: BLE001 - not knowing is an answer
        get_logger("compass").warning("could not work out reservations for the item screen: %s", exc)
        return None


def cmd_item(args: argparse.Namespace) -> int:
    settings, graph = _graph(args)
    if args.search:
        wanted = args.item.strip().lower()
        matches = [it for it in graph.reference.items.values() if wanted in it.name.lower()]
        matches.sort(key=lambda it: (not it.name.lower().startswith(wanted), len(it.name), it.name))
        if not matches:
            print(f"{INFO} No item name contains '{args.item}'.")
            return 0
        for it in matches[:25]:
            held = graph.account.owned(it.id) if graph.account is not None else 0
            print(f"  {it.id:>7}  {it.name:<44} {it.rarity:<10} {it.type:<18}" + (f" you hold {held:,}" if held else ""))
        if len(matches) > 25:
            print(f"  ... and {len(matches) - 25} more; narrow the search")
        print(f"{OK} {len(matches)} match(es). Show one with:  python -m compass item <id>")
        return 0
    try:
        item, chosen = graph.find(args.item)
    except LookupError_ as exc:
        print(f"{BAD} {exc}")
        return 1
    ledger = _ledger(settings)
    series = SeriesStore(Path(settings.storage.state_directory) / "market" / "series")
    # The same reservations the screen reads, so the two can never disagree
    # about what is committed and what is safe to sell.
    reservations = _reservations_for(args, settings, graph)
    view = item_screen.build(graph, item, ledger=ledger, series=series, reference_dir=settings.reference.directory,
                             quantity=args.qty, roi=args.roi / 100.0, chosen=chosen, freshness=_freshness_line(graph),
                             with_routes=not args.no_routes, reservations=reservations)
    for line in item_screen.render(view):
        print(line)
    return 0


def cmd_ledger_add(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    item_id, name = _resolve_item(settings, args.item)
    kinds = [(k, getattr(args, k)) for k in MANUAL_KINDS if getattr(args, k) is not None]
    if len(kinds) != 1:
        print(f"{BAD} Say exactly one of --bought, --sold, --arrived or --left, with the number of units.")
        return 1
    kind, quantity = kinds[0]
    if quantity <= 0:
        print(f"{BAD} The number of units must be positive.")
        return 1
    price = None
    if args.each is not None:
        try:
            price = parse_money(args.each)
        except ValueError as exc:
            print(f"{BAD} {exc}")
            return 1
    elif kind in ("bought", "sold"):
        print(f"{BAD} --each is needed for a purchase or a sale (what you paid or received per unit, e.g. --each \"24s 50c\").")
        return 1
    when = _dt.datetime.now(tz=_dt.timezone.utc)
    if args.when:
        parsed = parse_time(args.when)
        if parsed is None:
            try:
                parsed = _dt.datetime.fromisoformat(args.when)
                parsed = parsed if parsed.tzinfo else parsed.astimezone()
            except ValueError:
                print(f"{BAD} --when must be a date like 2026-09-08 or 2026-09-08T14:30.")
                return 1
        when = parsed
    row = add_manual(_manual_ledger_path(settings), item_id=item_id, kind=kind, quantity=quantity, unit_price=price,
                     when=when, note=args.note or "")
    each = f" at {format_gold(price)} each" if price is not None else ""
    print(f"{OK} Recorded: {quantity:,} x {name or item_id} {kind}{each}, {when.astimezone():%Y-%m-%d %H:%M}. "
          f"Entries are kept in {_manual_ledger_path(settings)} and never edited by the program; "
          f"a wrong one is cancelled by entering its opposite.")
    return 0


def cmd_ledger_list(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    path = _manual_ledger_path(settings)
    entries = read_manual(path)
    if args.item:
        item_id, _ = _resolve_item(settings, args.item)
        entries = [e for e in entries if e.item_id == item_id]
    print(f"Manual ledger: {path}")
    if not entries:
        print(f"{INFO} No manual entries" + (" for that item." if args.item else ". Add one with:  python -m compass ledger add \"Item\" --bought 10 --each \"24s 50c\""))
        return 0
    names = _item_names(settings)
    lookup: dict[int, str] = {}
    if names is not None:
        wanted = {e.item_id for e in entries}
        lookup = {int(r["id"]): str(r.get("name")) for r in read_rows(names) if r.get("id") in wanted}
    for e in sorted(entries, key=lambda e: e.at or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)):
        each = format_gold(e.unit_price) if e.unit_price is not None else "no price"
        when = e.at.astimezone().strftime("%Y-%m-%d %H:%M") if e.at else "-"
        print(f"  {when}  {e.manual_kind:8} {e.quantity:>9,}  {lookup.get(e.item_id, f'item {e.item_id}'):<36} {each:>12} each  {e.note}")
    print(f"{OK} {len(entries)} entr(y/ies).")
    return 0


def _window_path(settings: Settings, text: str | None) -> str:
    if not text:
        return "/"
    item_id, _ = _resolve_item(settings, text)
    return f"/item/{item_id}"


#: The title on the little box that says a window could not open.
WINDOW_TROUBLE = "GW2 Compass"


def no_console() -> bool:
    """Whether there is nowhere to print to.

    The desktop shortcut and the Startup one both run ``pythonw``, which has no
    console at all: ``print`` goes nowhere and a window that cannot open said
    nothing whatever - he double-clicked and the screen stayed empty (block 10,
    section 10).
    """
    said = getattr(sys, "stdout", None)
    if said is None:
        return True
    try:
        said.write("")
        said.flush()
    except Exception:                            # noqa: BLE001 - a handle that is not there
        return True
    return False


def say_it_on_screen(message: str, *, title: str = WINDOW_TROUBLE) -> bool:
    """One plain Windows message box, in the error's own words.

    Only when there is no console to print to, and only on Windows: everywhere
    else a printed line is the whole answer.
    """
    if not no_console() or os.name != "nt":
        return False
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, str(message), str(title), 0x10)
    except Exception:                            # noqa: BLE001 - a box nobody can draw is not a failure
        return False
    return True


def cmd_window(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    configure_logging(replace(settings.logging, console=False),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(role="window"))
    path = _window_path(settings, args.item)
    print(f"{OK} Opening the Compass window" + (f" on {args.item}" if args.item else "") + ". Close the window to stop.")
    # Opened by the logon task of "Start Compass when Windows starts" (block 16,
    # section 7): minimised, and nothing counted as looked at until his first
    # click or key in it.
    error = run_window(settings, path=path, at_logon=bool(getattr(args, "at_logon", False)))
    if error:
        print(f"{BAD} {error}")
        # Started from the shortcut there is no console: the same sentence goes
        # into the log and onto the screen, so a window that will not open is
        # never silence.
        get_logger("window").error("the window could not open: %s", error)
        say_it_on_screen(f"The Compass window could not open.\n\n{error}")
        return 1
    print(f"{OK} Window closed.")
    return 0


def cmd_map(args: argparse.Namespace) -> int:
    """The map in its own window, so it can live on another monitor.

    The same program serving a third page in a window of its own, with its own
    taskbar button and its own remembered placement.  It reads the map data,
    the tiles kept on this PC and the position feed, and writes nothing but
    where the window sat.
    """
    from .screens import map as screen

    settings = load_settings(args.config)
    configure_logging(replace(settings.logging, console=not getattr(args, "quiet", False)),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(role="map"))
    print(f"{OK} Opening the map. Close the window to stop.")
    error = run_window(settings, path="/map", title=screen.WINDOW_TITLE, load_data=False,
                       placement="map-placement.json",
                       on_port=lambda port: print(f"{OK} The map is at http://127.0.0.1:{port}/map"))
    if error:
        print(f"{BAD} {error}")
        return 1
    print(f"{OK} Window closed.")
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    """The health window: one small window that says whether everything is running.

    The same program serving a second page in a window of its own, so it has its
    own taskbar button and starts on its own at logon.  It reads the health
    files, the process list, the reference manifest, the NAS folder, the drop
    archive and Task Scheduler, and writes nothing anywhere.

    On the PC that records it is the Compass Recorder (block 23, section 3): it
    also keeps the three background jobs running, and closing it hides it.  On a
    PC that only views it is the health window it always was.
    """
    from .processes import machine_name
    from .viewer import is_viewer

    settings = load_settings(args.config)
    configure_logging(replace(settings.logging, console=not getattr(args, "quiet", False)),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(role="health"))
    if not is_viewer(settings):
        return _the_compass_recorder(args, settings)
    title = f"Compass on {machine_name().upper()}"
    print(f"{OK} Opening {title}. Close the window to stop.")
    error = run_window(settings, path="/health", title=title, load_data=False,
                       placement="health-placement.json",
                       on_port=lambda port: print(f"{OK} The health page is at http://127.0.0.1:{port}/health"))
    if error:
        print(f"{BAD} {error}")
        return 1
    print(f"{OK} Window closed.")
    return 0


def _the_compass_recorder(args: argparse.Namespace, settings: Settings) -> int:
    """The Compass Recorder: one copy on this PC.  A second one asks the first to
    show itself and exits at once."""
    from .recorder_program import PLACEMENT, PROGRAM, WINDOW_SIZE, AlreadyOpen, RecorderProgram

    program = RecorderProgram(settings, config=args.config)
    try:
        program.claim()
    except AlreadyOpen:
        shown = program.ask_the_first_to_show()
        program.log.info("a second %s was opened; %s", PROGRAM,
                         "the first one was brought to the front" if shown else "the first one did not answer")
        print(f"{INFO} {PROGRAM} is already running on this computer; "
              + ("its window was brought to the front." if shown else "it did not answer."))
        return 0
    program.log.info("%s started (pid %s)", PROGRAM, os.getpid())
    print(f"{OK} Opening {PROGRAM}. Closing its window hides it; the recording goes on.")

    def opened(port: int) -> None:
        print(f"{OK} The page is at http://127.0.0.1:{port}/health")
        program.opened_on(port)

    try:
        error = run_window(settings, path="/health", title=PROGRAM, load_data=False,
                           placement=PLACEMENT, size=WINDOW_SIZE, on_port=opened, hide_on_close=True,
                           recorder_program=program)
    finally:
        program.close()
    if error:
        print(f"{BAD} {error}")
        return 1
    print(f"{OK} {PROGRAM} ended with the Windows session.")
    return 0


def cmd_drops_fill_maps(args: argparse.Namespace) -> int:
    """The map of the old map-less lines of this PC's drop record, from the tracks it
    keeps, by the rule the listeners place a drop by now (block 26, section 5)."""
    from .droprecord import fill_maps

    settings = load_settings(args.config)
    try:
        said = fill_maps(settings.storage.state_directory, reference_dir=settings.reference.directory,
                         write=not args.dry_run)
    except ValueError as exc:
        print(f"{BAD} {exc}")
        return 2
    print(f"{OK} the drop record: {said['record']}")
    print(f"  lines {said['lines']:,}, without a map {said['mapless']:,}, filled {said['filled']:,}, "
          f"left {said['mapless'] - said['filled']:,}")
    for why, many in sorted(said["left"].items()):
        print(f"    left because {why}: {many:,}")
    for day, tally in sorted(said["by_day"].items()):
        print(f"  {day}: without a map {tally['mapless']:,}, filled {tally['filled']:,}")
    if said["written"]:
        print(f"{OK} written anew; the record as it was is kept beside it: {said['backup']}")
    elif args.dry_run:
        print("  (a dry run: nothing written)")
    else:
        print("  nothing to write")
    return 0


def cmd_karma_import_arcdps(args: argparse.Namespace) -> int:
    """The runs before the karma add-on, once, from ArcDPS's saved logs (block DR1, section 3):
    every .zevtc under the folder into the karma record on this PC, a log already there skipped by
    its name and size.  Run on DEDICATED-PC, at the install."""
    from .karma.arcdps import import_logs
    from .processes import machine_name

    settings = load_settings(args.config)
    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"{BAD} there is no folder {folder}")
        return 2
    print(f"reading every saved log under {folder} ...")
    said = import_logs(settings.storage.state_directory, folder, machine=machine_name().upper(), say=print)
    print(f"{OK} {said['found']:,} saved logs found: {said['read']:,} read, {said['skipped']:,} already in the "
          f"karma record, {len(said['unreadable']):,} could not be read")
    for why in said["unreadable"]:
        print(f"    could not be read: {why}")
    print(f"  {said['kills']:,} kills written" + (f", {said['earliest'] and _clock_of(said['earliest'])} to "
                                                  f"{said['latest'] and _clock_of(said['latest'])}" if said["kills"] else ""))
    for character, many in sorted(said["by_character"].items(), key=lambda kv: -kv[1]):
        print(f"    {character}: {many:,}")
    if said["days"]:
        print(f"  into the karma record's days {', '.join(said['days'])}")
    return 0


def cmd_rotations_status(args: argparse.Namespace) -> int:
    """The rotations read once per game build (rotation 1, section 1): which builds, when, at which game build,
    and every character's match - from builds.json and the build files, no request."""
    from .rotations.status import lines

    settings = load_settings(args.config)
    for line in lines(settings.reference.directory, lists=bool(getattr(args, "lists", False))):
        print(line)
    return 0


def cmd_history_status(args: argparse.Namespace) -> int:
    """The price history store on one page (history 1, section 1): items per kind and source,
    the earliest and latest day, the store's bytes, what is missing against the item list."""
    from .history.status import item_list, page
    from .history.store import HistoryStore

    root = Path(args.into)
    if not root.is_dir():
        print(f"{BAD} there is no history store at {root}")
        return 2
    store = HistoryStore(root, nas=args.nas or None)
    for line in page(store, items=item_list(root)):
        print(line)
    return 0


def cmd_history_import_gw2ei(args: argparse.Namespace) -> int:
    """GW2EI's price history into the store, once (history 1, section 2): its daily, hourly,
    minute and raw tables, read only, item by item; resumable.  Run on DEDICATED-PC with
    GW2EI closed."""
    from .history.gw2ei import Refused, import_gw2ei
    from .history.logbook import close, tool_log
    from .history.store import KINDS, HistoryStore, StoreBusy, UnreadableFile, refuse_outside_the_guard

    kinds = [k.strip() for k in str(args.kinds).split(",") if k.strip()]
    unknown = [k for k in kinds if k not in KINDS]
    if unknown:
        print(f"{BAD} not a kind of the history store: {', '.join(unknown)} (the kinds are {', '.join(KINDS)})")
        return 2
    items = [int(i) for i in str(args.items).split(",") if i.strip()] if args.items else None
    root = Path(args.into)
    if args.nas:
        refuse_outside_the_guard(args.nas, "a NAS copy of the history store")
    # The tool's log first (refused outside the tests' folder before anything is made): what the store
    # says as it opens - a damaged file set aside - lands in the log as well as on the screen (history 1b).
    log, say = tool_log(root, "import-gw2ei")
    say(f"GW2EI import into {root}" + (f", a copy of every file to {args.nas}" if args.nas else "")
        + f"; reading {args.db} read only")
    try:
        store = HistoryStore(root, nas=args.nas or None, log=log, say=say, writer="the GW2EI import")
    except StoreBusy as exc:
        log.error("%s", exc)
        print(f"{BAD} {exc}")
        close(log)
        return 1
    try:
        import_gw2ei(args.db, store, kinds=kinds, items=items, say=say)
    except Refused as exc:
        say(f"refused: {exc}")
        print(f"{BAD} {exc}")
        return 1
    except UnreadableFile as exc:
        log.error("%s", exc)
        print(f"{BAD} {exc}")
        return 1
    except KeyboardInterrupt:
        say("Stopped. Everything written so far is kept; the same line again continues where this stopped.")
        raise
    finally:
        store.checkpoint()
        store.unlock()
        close(log)
    print(f"{OK} the GW2EI import is done; python -m compass history status --into \"{root}\" shows the store")
    return 0


def cmd_history_pull_datawars2(args: argparse.Namespace) -> int:
    """DataWars2's daily history of every item since 2012 into the store, once (history 1,
    section 3): two items a request, a request a second at most; resumable, stoppable with
    Ctrl+C and continued by the same line.  Never a daily pull."""
    import datetime as _dtm

    from .history.datawars2 import item_list, pull_datawars2
    from .history.logbook import close, tool_log
    from .history.status import ITEMS_FILE
    from .history.store import HistoryStore, StoreBusy, UnreadableFile, refuse_outside_the_guard

    if args.seconds_between < 1.0:
        print(f"{BAD} the pull never asks faster than one request a second "
              f"(--seconds-between {args.seconds_between:g})")
        return 2
    if args.per_request < 1:
        print(f"{BAD} at least one item a request (--per-request {args.per_request})")
        return 2
    root = Path(args.into)
    refuse_outside_the_guard(root, "a history store")
    if args.nas:
        refuse_outside_the_guard(args.nas, "a NAS copy of the history store")
    if args.all:
        prices = Path(args.prices) if args.prices else Path(load_settings(args.config).storage.directory) \
            / "market" / "prices"
        try:
            items, snapshot = item_list(prices)
        except FileNotFoundError as exc:
            print(f"{BAD} {exc}")
            return 1
    else:
        items, snapshot = [int(i) for i in str(args.items).split(",") if i.strip()], "the items named"
    # The tool's log first: what the store says as it opens lands in it (history 1b).
    log, say = tool_log(root, "pull-datawars2")
    say(f"DataWars2 pull into {root}" + (f", a copy of every file to {args.nas}" if args.nas else "")
        + f"; the item list: {snapshot}; asking {args.site}")
    try:
        store = HistoryStore(root, nas=args.nas or None, log=log, say=say, writer="the DataWars2 pull")
    except StoreBusy as exc:
        log.error("%s", exc)
        print(f"{BAD} {exc}")
        close(log)
        return 1
    if args.all:
        write_json_atomically(root / ITEMS_FILE, {
            "what": "the item list the DataWars2 pull was pointed at: every item of the newest prices snapshot",
            "snapshot": snapshot, "taken_at": _dtm.datetime.now(_dtm.timezone.utc).isoformat(), "items": items})
    try:
        said = pull_datawars2(store, items, per_request=args.per_request, seconds_between=args.seconds_between,
                              say=say, base=args.site, note=lambda text: log.info("%s", text))
        if store.nas is not None:
            caught = store.catch_up_the_nas()
            waiting = store.waiting_for_the_nas()
            say(f"The NAS copy at {store.nas.root}: " + (f"{counted(caught, 'file')} caught up; " if caught else "")
                + ("it holds every file of the store" if not waiting else f"{counted(waiting, 'file')} not there yet"
                   + (f" ({store.nas.down})" if store.nas.down else "")))
            # Each already in the tool's log, written the moment it happened: the screen gets it once
            # too (history 1c: a refusal was said twice).
            for sentence in store.nas.refused + store.nas.failed:
                print(f"  {sentence}", flush=True)
    except UnreadableFile as exc:
        log.error("%s", exc)
        print(f"{BAD} {exc}")
        return 1
    except KeyboardInterrupt:
        say("Stopped. Every item pulled so far is kept; the same line again continues at the next one.")
        raise
    finally:
        store.checkpoint()
        store.unlock()
        close(log)
    if said.stopped:
        print(f"{BAD} the pull stopped: {said.stopped}")
        return 1
    print(f"{OK} the DataWars2 pull is done; python -m compass history status --into \"{root}\" shows the store")
    return 0


def _clock_of(t: float) -> str:
    import datetime as _dtm

    return _dtm.datetime.fromtimestamp(t).strftime("%d %b %H:%M:%S")


def cmd_recorder_task(args: argparse.Namespace) -> int:
    """The one logon task of the Compass Recorder (block 23, section 3e).

    --install: "GW2 Compass Recorder" registered, then the three tasks it replaces
    removed - "GW2 Compass Market Recorder", "GW2 Compass gw2app Puller" and "GW2
    Compass Health Window" - each said.  --remove: "GW2 Compass Recorder" removed; the
    three old tasks are not put back.  The Compass window's own task, "GW2 Compass
    Window", is never touched here."""
    from .logon import RecorderTask

    settings = load_settings(args.config)
    task = RecorderTask(settings)
    said = task.install() if args.install else task.remove()
    for line in said["lines"]:
        print(f"{OK if line['ok'] else BAD} {line['words']}")
    return 0 if said["ok"] else 1


def cmd_mcp(args: argparse.Namespace) -> int:
    """Answer questions over the Model Context Protocol, on standard input and output.

    Started by the Claude app, never by hand: standard output is the protocol's,
    so this prints nothing.  Every question only reads; the resident data sits on
    a copy of his state that goes when the server goes.
    """
    from .mcp import run_stdio

    return run_stdio(load_settings(args.config))


def cmd_door_setup(args: argparse.Namespace) -> int:
    """Turn the door on and print the one-time setup code the login page asks for first."""
    from .mcp.door import SETUP_CODE_WORDS, door_folder, port_of, setup

    settings = load_settings(args.config)
    code = setup(settings.storage.state_directory)
    port = port_of(settings.storage.state_directory)
    print(f"{OK} The door is on. It listens on this computer only (127.0.0.1:{port}) once it is running:")
    print("       python -m compass door run")
    print(f"       Files: {door_folder(settings.storage.state_directory)}")
    print()
    print(f"       Setup code ({SETUP_CODE_WORDS} words, valid for 24 hours, shown only this once):")
    print()
    print(f"           {code}")
    print()
    print("       The login page asks for it once, before you choose your pass phrase.")
    return 0


def cmd_door_switch(args: argparse.Namespace) -> int:
    from .mcp.door import switch

    settings = load_settings(args.config)
    on = args.door_command == "on"
    if not switch(settings.storage.state_directory, on):
        print(f"{BAD} The door has never been set up. Run 'python -m compass door setup' first.")
        return 1
    print(f"{OK} The door is {'on' if on else 'off'}. "
          + ("Start it with: python -m compass door run" if on else "A running door closes itself within ten seconds."))
    return 0


def cmd_door_address(args: argparse.Namespace) -> int:
    """Pin the tunnel's public https address, so the door always names itself by it (phone 1)."""
    from .mcp.door import address_of, pin_address

    settings = load_settings(args.config)
    refused = pin_address(settings.storage.state_directory, args.address)
    if refused:
        print(f"{BAD} {refused}")
        return 1
    address = address_of(settings.storage.state_directory)
    print(f"{OK} The door now names itself {address}. In the Claude app the connector's address is:")
    print(f"       {address}/mcp")
    print("       A running door takes it the next time it starts (python -m compass door off, then on).")
    return 0


def cmd_door_status(args: argparse.Namespace) -> int:
    from .mcp.door import Login, QuestionLog, door_folder, read_door, read_health as read_door_health

    settings = load_settings(args.config)
    state = settings.storage.state_directory
    door = read_door(state)
    if not door:
        print(f"{INFO} The door has never been set up (no {door_folder(state) / 'door.json'}).")
        return 0
    running = door_running(settings)
    health = read_door_health(state)
    print(f"  switched       {'on' if door.get('on') else 'off'}, port {door.get('port')}")
    print(f"  address        {door.get('address') or 'not pinned: named by the Host each request carries'}")
    doing = f" - {health.get('doing')}" if running and health.get("doing") else ""
    print(f"  running        {('yes, pid ' + str(running.pid)) if running else 'no'}{doing}")
    code = door.get("setup_code") or {}
    print(f"  setup code     made {_when(door.get('set_up_at'))}, valid until {_when(code.get('expires_at'))}")
    login = Login(door_folder(state))
    print(f"  pass phrase    {'set' if login.has_pass_phrase else 'not set yet'}; "
          f"{counted(len(login.data.get('clients') or {}), 'client')} registered")
    last = QuestionLog(door_folder(state)).last()
    said = (f"{last.get('tool')} at {_when(last.get('at'))} from {last.get('client') or 'a client'}"
            + (f": \"{last.get('question')}\"" if last.get("question") else "")
            if last else "none yet")
    print(f"  last question  {said}")
    return 0


def cmd_door_run(args: argparse.Namespace) -> int:
    """The door process itself: the questions on 127.0.0.1 while door.json says on."""
    from .mcp import run_door

    return run_door(load_settings(args.config))


def cmd_serve(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    # One server per port, so the port is part of the name: two servers on one
    # machine must not share a file that either of them may try to rename.
    configure_logging(replace(settings.logging, console=False),
                      secrets=[settings.api_key] if settings.api_key else [],
                      filename=log_file_for(role=f"serve-{args.port}"))
    from .window import note_the_port, unnote_the_port

    state = AppState(settings)
    server = make_server(settings, state, port=args.port)
    state.start_background()
    host, port = server.server_address[0], server.server_address[1]
    # A served window is found by the in-game overlay the way the window is (overlay 1, section 1).
    note_the_port(settings, port, state)
    print(f"{OK} Serving on http://{host}:{port}/ (this computer only). Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        unnote_the_port(settings, state)
        state.stop()
        server.server_close()
    print(f"\n{OK} Stopped.")
    return 0


def cmd_account(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    state = AccountState.for_this_pc(settings)
    reference_currencies: dict[int, str] = {}
    currencies_file = Path(settings.reference.directory) / "api-currencies" / "currencies.jsonl"
    if currencies_file.is_file():
        reference_currencies = {int(r["id"]): str(r.get("name")) for r in read_rows(currencies_file) if r.get("id") is not None}
    print("Account state (from the recorder's latest snapshots)")
    if not state.loaded:
        print(f"{INFO} Nothing recorded yet. The recorder's holdings job needs a key with the account, "
              f"inventories, characters, unlocks, wallet and progression permissions.")
        return 0
    print(f"  holdings as of         {_when(state.holdings_at)}   ({len(state.holdings):,} distinct items)")
    print(f"  characters as of       {_when(state.account_at)}   ({len(state.characters)} characters)")
    print(f"  recipes unlocked       {len(state.known_recipes):,}" if state.area_observed("recipes")
          else f"  recipes unlocked       {state.not_recorded('recipes')}")
    if state.area_observed("dailycrafting"):
        print(f"  dailies done today     {', '.join(sorted(state.daily_done)) or 'none'}")
    else:
        print(f"  dailies done today     {state.not_recorded('dailycrafting')}")
    print(f"  mastery tracks         {len(state.masteries)} recorded" if state.area_observed("masteries")
          else f"  mastery tracks         {state.not_recorded('masteries')}")
    if state.daily_unmapped:
        print(f"{INFO} daily craft ids the fixed table does not know: {', '.join(state.daily_unmapped)} - tell the developer")
    missing = [s for s in state.areas.values() if not s.observed]
    if missing:
        print()
        print("Areas not observed in the latest snapshot (missing never means zero)")
        for status in sorted(missing, key=lambda s: s.area):
            since = f"last seen {_when(status.last_observed)}" if status.last_observed else "never seen"
            print(f"  {status.area:<28} {since}   {status.error or ''}")
    print()
    print("Crafting")
    for character in sorted(state.characters, key=lambda c: c.name):
        crafts = ", ".join(f"{d} {r}" + ("" if d in character.active else " (inactive)")
                           for d, r in sorted(character.crafting.items(), key=lambda kv: -kv[1]) if r > 0)
        print(f"  {character.name:<22} {character.profession:<13} lvl {character.level:>3}   {crafts or '-'}")
    if state.wallet:
        print()
        print("Wallet")
        for currency_id, amount in sorted(state.wallet.items(), key=lambda kv: -kv[1])[:12]:
            name = reference_currencies.get(currency_id, f"currency {currency_id}")
            shown = format_gold(amount) if currency_id == 1 else f"{amount:,}"
            print(f"  {name:<28} {shown:>16}")
    for problem in state.problems:
        print(f"{INFO} {problem}")
    return 0


# --------------------------------------------------------------------------- #
# Wiring                                                                      #
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m compass",
        description="GW2 Compass reference data: load, refresh, review.",
    )
    # argparse reads '%' in help text as a format code; the default folder contains one.
    parser.add_argument("--config", help=(f"path to the settings file (default: {DEFAULT_CONFIG_FILENAME} "
                                          f"in the current folder or in {DEFAULT_CONFIG_DIR})").replace("%", "%%"))
    parser.add_argument("--debug", action="store_true", help="show technical detail on failure")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("init", help="create the settings file")
    p.add_argument("--force", action="store_true", help="overwrite an existing settings file")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("status", help="what is loaded, which version, how old")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("refresh", help="pull every source that is due")
    p.add_argument("sources", nargs="*",
                   help="only these sources, or a group: 'curated' (the hand-obtained files), "
                        "'web' (websites and the wiki), 'api' (the Guild Wars 2 API datasets), "
                        "'all' (default)")
    p.add_argument("--force", action="store_true", help="refresh even if not due")
    p.set_defaults(func=cmd_refresh)

    p = sub.add_parser("review", help="show an update that was held back")
    p.add_argument("source")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("adopt", help="put a held-back update into use")
    p.add_argument("source")
    p.set_defaults(func=cmd_adopt)

    p = sub.add_parser("reject", help="discard a held-back update")
    p.add_argument("source")
    p.set_defaults(func=cmd_reject)

    market = sub.add_parser("market", help="the market recorder: prices, order books, holdings").add_subparsers(dest="market_command")
    p = market.add_parser("run", help="record continuously (Ctrl+C to stop)")
    p.add_argument("--once", action="store_true", help="run whatever is due once, then exit")
    p.add_argument("--force", action="store_true", help="with --once: run every job, due or not")
    p.add_argument("--cycles", type=int, default=None, help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_market_run)
    p = market.add_parser("start", help="start it in the background with no window, detached from this shell")
    p.set_defaults(func=cmd_market_start)
    p = market.add_parser("status", help="what it recorded, when it is next due, and disk growth")
    p.set_defaults(func=cmd_market_status)

    p = sub.add_parser("merge", help="fold in what the other PCs wrote down (the recorder does this once a minute)")
    p.add_argument("--quiet", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_merge)

    p = sub.add_parser("publish", help="one pass of the mirror's publisher, by hand")
    p.add_argument("--quiet", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_publish)

    projects = sub.add_parser("projects", help="goals, what they need, and what to do next")
    projects_sub = projects.add_subparsers(dest="projects_command")
    p = projects_sub.add_parser("dead-ends", help="walk every legendary and collection; list where the data runs out")
    p.add_argument("--top", type=int, default=25, help="how many of the worst to print (default 25)")
    p.add_argument("--out", default=None, help="write the whole ranked list to this file")
    p.add_argument("--report", default=None, help="write the grouped, readable list to this file")
    p.add_argument("--even-if-stale", action="store_true",
                   help="walk even when a source it depends on is stale or mid-refresh "
                        "(the report says which)")
    p.set_defaults(func=cmd_projects_dead_ends)

    p = projects_sub.add_parser("list", help="every project, in the order they are served")
    p.set_defaults(func=cmd_projects_list)
    p = projects_sub.add_parser("add", help="add a project by naming a legendary, collection, skin or item")
    p.add_argument("goal", help="what you are working towards")
    p.add_argument("--qty", type=int, default=1, help="how many (default 1)")
    p.add_argument("--id", type=int, help="the item or achievement id, when two things share a name")
    p.add_argument("--priority", choices=list(PRIORITIES), help="High, Medium or Low (default Medium)")
    p.set_defaults(func=cmd_projects_add)
    p = projects_sub.add_parser("remove", help="take a project off the list")
    p.add_argument("name")
    p.set_defaults(func=cmd_projects_remove)
    p = projects_sub.add_parser("priority", help="move a project up or down the order")
    p.add_argument("name")
    p.add_argument("priority", choices=list(PRIORITIES))
    p.set_defaults(func=cmd_projects_priority)
    p = projects_sub.add_parser("do-next",
                                help="print the Command Center's Do next lines as text")
    p.set_defaults(func=cmd_projects_do_next)
    p = projects_sub.add_parser("plan", help="print a project's plan as text, exactly as the screen shows it")
    p.add_argument("name")
    p.add_argument("--out", help="also write it to a file")
    p.set_defaults(func=cmd_projects_plan)

    refresh_job = sub.add_parser(
        "refresh-job",
        help="the background refresh: checks hourly whether the game updated or a source is overdue",
    ).add_subparsers(dest="refresh_job_command")
    p = refresh_job.add_parser("run", help="check every hour and refresh what is due (Ctrl+C to stop)")
    p.add_argument("--quiet", action="store_true", help="log to the file only")
    p.add_argument("--passes", type=int, default=None, help="stop after this many checks (for testing)")
    p.set_defaults(func=cmd_refresh_job_run)
    p = refresh_job.add_parser("start", help="start it in the background with no window, detached from this shell")
    p.set_defaults(func=cmd_refresh_job_start)
    p = refresh_job.add_parser("status", help="what it last did, and when it is next due")
    p.set_defaults(func=cmd_refresh_job_status)

    p = sub.add_parser("check", help="every data contract and every golden question, against the data in use")
    p.set_defaults(func=cmd_check)
    p = sub.add_parser("account", help="characters, crafting levels, wallet and holdings as last recorded")
    p.set_defaults(func=cmd_account)
    p = sub.add_parser("window", help="open the Compass window (the item screen) on the second monitor")
    p.add_argument("item", nargs="?", default=None, help="item id or exact name to open on")
    p.add_argument("--at-logon", action="store_true",
                   help="opened by the logon task of the switch Start Compass when Windows starts: "
                        "minimised, and nothing counted as looked at until the first click or key")
    p.set_defaults(func=cmd_window)
    p = sub.add_parser("health", help="the health window: is everything running, and is the data current "
                                      "(on the PC that records: the Compass Recorder)")
    p.add_argument("--quiet", action="store_true", help="log to the file only")
    p.set_defaults(func=cmd_health)
    p = sub.add_parser("drops-fill-maps", help="fill the map of the drop record's old map-less lines from the "
                                               "tracks this PC keeps (block 26)")
    p.add_argument("--dry-run", action="store_true", help="count what would be filled, write nothing")
    p.set_defaults(func=cmd_drops_fill_maps)
    karma = sub.add_parser("karma", help="the diminishing-returns study's karma record").add_subparsers(
        dest="karma_command")
    p = karma.add_parser("import-arcdps", help="the runs before the karma add-on, once: every ArcDPS saved log "
                                               "under a folder into the karma record (block DR1)")
    p.add_argument("folder", help="the folder holding the saved logs (.zevtc), searched with its subfolders")
    p.set_defaults(func=cmd_karma_import_arcdps)
    history = sub.add_parser("history", help="the price history store: GW2EI's eight weeks and DataWars2's years, "
                                             "kept per item (history 1)").add_subparsers(dest="history_command")
    p = history.add_parser("status", help="what the store holds: items per kind and source, the earliest and latest "
                                          "day, its bytes, and what is missing against the item list")
    p.add_argument("--into", required=True, help="the store's folder")
    p.add_argument("--nas", help="the NAS copy's folder, to say which files are not there yet")
    p.set_defaults(func=cmd_history_status)
    p = history.add_parser("import-gw2ei", help="GW2EI's price history into the store, once: its daily, hourly, "
                                                "minute and raw tables, read only and item by item; resumable")
    p.add_argument("--db", required=True, help="GW2EI's market.db (opened read only; GW2EI must be closed)")
    p.add_argument("--into", required=True, help="the store's folder")
    p.add_argument("--nas", help="a second copy of every file, checked and never shortened (the permanent record)")
    p.add_argument("--kinds", default="daily,hourly,minute,raw", help="which tables, comma separated "
                                                                      "(default: all four)")
    p.add_argument("--items", help="only these item ids, comma separated")
    p.set_defaults(func=cmd_history_import_gw2ei)
    p = history.add_parser("pull-datawars2", help="DataWars2's daily history of every item since 2012 into the "
                                                  "store, once: two items a request, a request a second at most; "
                                                  "resumable (Ctrl+C stops, the same line continues)")
    p.add_argument("--into", required=True, help="the store's folder")
    p.add_argument("--nas", help="a second copy of every file, checked and never shortened (the permanent record)")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("--items", help="only these item ids, comma separated")
    which.add_argument("--all", action="store_true", help="every item of the newest prices snapshot on this PC")
    p.add_argument("--per-request", type=int, default=2, help="items asked in one request (default 2)")
    p.add_argument("--seconds-between", type=float, default=1.0,
                   help="the pause after each answer before the next request; never under 1.0 (default 1.0)")
    p.add_argument("--prices", help="the prices snapshots' folder the item list is read from (default: the "
                                    "archive's market/prices in the settings)")
    p.add_argument("--site", default="https://api.datawars2.ie",
                   help="the site's address (default https://api.datawars2.ie; another only for a test stand-in)")
    p.set_defaults(func=cmd_history_pull_datawars2)
    rotations = sub.add_parser("rotations", help="the rotation helper's builds, read once per game build "
                                                 "(rotation 1)").add_subparsers(dest="rotations_command")
    p = rotations.add_parser("status", help="the builds read, when and at which game build, and each character's match")
    p.add_argument("--lists", action="store_true",
                   help="every character's pick list in its groups, each entry's words (block 49)")
    p.set_defaults(func=cmd_rotations_status)
    p = sub.add_parser("recorder-task", help="the Compass Recorder's logon task: --install registers it and removes "
                                             "the three it replaces; --remove removes it")
    which = p.add_mutually_exclusive_group(required=True)
    which.add_argument("--install", action="store_true", help="register GW2 Compass Recorder, remove the old three")
    which.add_argument("--remove", action="store_true", help="remove GW2 Compass Recorder")
    p.set_defaults(func=cmd_recorder_task)
    p = sub.add_parser("map", help="the live map in its own window: where you are, and what is on this map")
    p.add_argument("--quiet", action="store_true", help="log to the file only")
    p.set_defaults(func=cmd_map)

    p = sub.add_parser("mcp", help="answer questions for the Claude app over standard input and output "
                                   "(read-only; started by the app, not by hand)")
    p.set_defaults(func=cmd_mcp)
    door = sub.add_parser(
        "door", help="the door: the same questions over HTTP behind a login, on this computer only (127.0.0.1)",
    ).add_subparsers(dest="door_command")
    p = door.add_parser("setup", help="turn the door on and print the one-time setup code for the login page")
    p.set_defaults(func=cmd_door_setup)
    p = door.add_parser("on", help="switch the door on again (then start it with 'door run')")
    p.set_defaults(func=cmd_door_switch)
    p = door.add_parser("off", help="switch the door off (a running door closes itself within ten seconds)")
    p.set_defaults(func=cmd_door_switch)
    p = door.add_parser("address", help="pin the tunnel's public https address the door names itself by")
    p.add_argument("address", help="the tunnel's address, e.g. https://dedicated-pc.tail1234.ts.net")
    p.set_defaults(func=cmd_door_address)
    p = door.add_parser("status", help="what the door's files say: on or off, running, pass phrase, last question")
    p.set_defaults(func=cmd_door_status)
    p = door.add_parser("run", help="the door process itself: the questions on 127.0.0.1 while the door is on")
    p.add_argument("--quiet", action="store_true", help="log to the file only")
    p.set_defaults(func=cmd_door_run)
    p = sub.add_parser("serve", help="run the local server without opening a window (for a browser tab)")
    p.add_argument("--port", type=int, default=None, help="port on 127.0.0.1 (default: the window.port setting)")
    p.set_defaults(func=cmd_serve)
    p = sub.add_parser("item", help="the item screen in text: market now, your position, cost basis, history, the book walked")
    p.add_argument("item", help="item id or exact name; with --search, any part of a name")
    p.add_argument("--qty", type=int, default=None, help="units to walk the book for (default: what you can safely sell, else 1)")
    p.add_argument("--roi", type=float, default=10.0, help="target return in percent for the required price (default 10)")
    p.add_argument("--search", action="store_true", help="list every item whose name contains the text, with ids")
    p.add_argument("--no-routes", action="store_true", help="skip the worth/cheapest-route walk (faster)")
    p.set_defaults(func=cmd_item)
    ledger = sub.add_parser("ledger", help="manual trades the API cannot see: vendor, forge, player, guild bank").add_subparsers(dest="ledger_command")
    p = ledger.add_parser("add", help="record one manual trade")
    p.add_argument("item", help="item id or exact name")
    p.add_argument("--bought", type=int, default=None, metavar="N", help="units bought outside the trading post")
    p.add_argument("--sold", type=int, default=None, metavar="N", help="units sold outside the trading post")
    p.add_argument("--arrived", type=int, default=None, metavar="N", help="units that arrived some other way (drop, craft, forge)")
    p.add_argument("--left", type=int, default=None, metavar="N", help="units that left some other way (forge input, gift, guild bank)")
    p.add_argument("--each", default=None, help="price per unit, e.g. \"24s 50c\" (needed for bought/sold)")
    p.add_argument("--when", default=None, help="when it happened, e.g. 2026-09-08 or 2026-09-08T14:30 (default: now)")
    p.add_argument("--note", default=None, help="a few words, e.g. \"vendor in Lion's Arch\"")
    p.set_defaults(func=cmd_ledger_add)
    p = ledger.add_parser("list", help="show the manual entries")
    p.add_argument("item", nargs="?", default=None, help="only this item (id or exact name)")
    p.set_defaults(func=cmd_ledger_list)
    p = sub.add_parser("value", help="what a stack is worth if sold right now")
    p.add_argument("item", help="item id or exact name (in quotes)")
    p.add_argument("--qty", type=int, default=1, help="how many (default 1)")
    p.set_defaults(func=cmd_value)
    # Its own process since 2026-09-11: the recorder does ArenaNet fetches and the
    # price series, nothing else.  Bare "gw2app" still reports, as it always did.
    gw2app = sub.add_parser("gw2app", help="the gw2.app puller: its own process for the item pages")
    gw2app.set_defaults(func=cmd_gw2app)
    gw2app_sub = gw2app.add_subparsers(dest="gw2app_command")
    p = gw2app_sub.add_parser("run", help="pull continuously (Ctrl+C to stop); resumes where it left off")
    p.add_argument("--quiet", action="store_true", help="no console output (what the windowless launcher uses)")
    p.set_defaults(func=cmd_gw2app_run)
    p = gw2app_sub.add_parser("start", help="start it in the background with no window, detached from this shell")
    p.set_defaults(func=cmd_gw2app_start)
    p = gw2app_sub.add_parser("status", help="what has arrived, how fast, and anything it could not fetch")
    p.set_defaults(func=cmd_gw2app)

    p = sub.add_parser("currencies", help="what each wallet currency is worth in gold, derived from the vendors")
    p.add_argument("--only", help="comma-separated currency names to derive (default: all)")
    p.add_argument("--no-save", action="store_true", help="show the ladders without saving them for cost/value")
    p.set_defaults(func=cmd_currencies)

    p = sub.add_parser("currency-routes", help="search the currency routes once when the reference changed "
                                               "(the refresh job runs this; it says one line and ends)")
    p.add_argument("--force", action="store_true", help="search even when the saved routes are current")
    p.set_defaults(func=cmd_currency_routes)

    p = sub.add_parser("cost", help="the cheapest known way to obtain an item: buy or craft")
    p.add_argument("item", help="item id or exact name (in quotes)")
    p.add_argument("--qty", type=int, default=1, help="how many (default 1)")
    p.set_defaults(func=cmd_cost)

    watch = sub.add_parser("watch", help="the manual watchlist (the five-minute lane adds your watch conditions, the flips list and your open orders)").add_subparsers(dest="watch_command")
    p = watch.add_parser("list", help="show the manual watchlist")
    p.set_defaults(func=cmd_watch_list)
    p = watch.add_parser("add", help="add an item by id or exact name")
    p.add_argument("item")
    p.add_argument("--note", default=None, help="why you are watching it")
    p.set_defaults(func=cmd_watch_add)
    p = watch.add_parser("remove", help="remove an item by id or exact name")
    p.add_argument("item")
    p.set_defaults(func=cmd_watch_remove)
    return parser


#: What each long-running program writes into its own health file when it ends
#: on an error, so the health window can say why rather than only that it stopped.
LAST_WORDS: list[Any] = []


def last_words(exc: BaseException, args: argparse.Namespace | None = None) -> str:
    """The traceback in the program's own log and "ended: <reason>" in its health file.

    On 16 September the recorder and the puller both died with nothing in either
    log: this boundary caught the error and printed it to a console that a
    windowless program does not have, so the launchers' own handlers never ran
    either.  Whatever else happens, a death leaves its reason where somebody can
    read it afterwards.
    """
    import logging
    import traceback

    reason = f"{exc.__class__.__name__}: {exc}".strip()[:300]
    if getattr(exc, "compass_last_words", False):
        return reason
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    package = logging.getLogger("gw2api")
    try:
        if not any(isinstance(h, logging.FileHandler) for h in package.handlers):
            # It died before its log was set up: the settings' log folder, and
            # the file this command would have written to.
            settings = load_settings(getattr(args, "config", None))
            configure_logging(replace(settings.logging, console=False), filename=log_file_for(args))
        package.critical("ended: %s\n%s", reason, text)
    except BaseException:                    # noqa: BLE001 - the reason is still said below
        pass
    for say in list(LAST_WORDS):
        try:
            say(f"ended: {reason}")
        except BaseException:                # noqa: BLE001 - last words must never raise
            pass
    try:
        exc.compass_last_words = True        # type: ignore[attr-defined]
    except (AttributeError, TypeError):
        pass
    return reason


#: The commands that produce data, which a PC that only views never runs.
PRODUCERS = {"cmd_market_run": "market recorder", "cmd_market_start": "market recorder",
             "cmd_merge": "merge job", "cmd_publish": "publisher",
             "cmd_gw2app_run": "gw2.app puller", "cmd_gw2app_start": "gw2.app puller",
             "cmd_refresh_job_run": "refresh job", "cmd_refresh_job_start": "refresh job",
             "cmd_refresh": "refresh",
             # The karma record's master is DEDICATED-PC's (block DR1, section 3): an import on a
             # viewer would write a record that never travels.
             "cmd_karma_import_arcdps": "karma record's import",
             # The price history is DEDICATED-PC's, beside GW2EI's database and the NAS (history 1).
             "cmd_history_import_gw2ei": "GW2EI history import",
             "cmd_history_pull_datawars2": "DataWars2 history pull"}


def _refused_on_a_viewer(args: argparse.Namespace) -> str:
    """The sentence a producing command says on a viewer, or ""."""
    program = PRODUCERS.get(getattr(getattr(args, "func", None), "__name__", ""))
    if not program:
        return ""
    try:
        settings = load_settings(args.config)
    except Exception:  # noqa: BLE001 - the command itself says what is wrong with its settings
        return ""
    from .viewer import is_viewer, refused

    return refused(settings, program) if is_viewer(settings) else ""


def main(argv: Sequence[str] | None = None, *, from_launcher: bool = False) -> int:
    """The command line.  ``from_launcher``: a windowless launcher's call, which
    wants the error back once its last words are written, so its own handler runs."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        print("\nFirst time here? Run:  python -m compass init")
        return 0
    refusal = _refused_on_a_viewer(args)
    if refusal:
        print(f"{BAD} {refusal}.")
        return 1
    # The commit this program runs, read ONCE now, at its start (block 51, section 3): every health file it writes
    # says this one, whatever the folder holds later.
    from .version import running_commit

    running_commit()
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    except BaseException as exc:  # noqa: BLE001 - the boundary that hides tracebacks
        last_words(exc, args)
        if from_launcher:
            raise
        return report_failure(exc, debug=args.debug)


__all__ = ["main", "build_parser"]
