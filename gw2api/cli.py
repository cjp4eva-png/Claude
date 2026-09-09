"""The command line, written for someone who is not a developer.

Every command follows the same contract: do one thing, say plainly whether it
worked, and if it did not, say what to do about it.  No stack traces unless
``--debug`` is asked for - a traceback is a message to a programmer, and the
person running this is not one.

    python3 -m gw2api init      create the config file
    python3 -m gw2api check     is everything set up correctly?
    python3 -m gw2api status    what is it doing right now?
    python3 -m gw2api sweep     collect one snapshot
    python3 -m gw2api run       keep collecting on a schedule
    python3 -m gw2api gaps      what is missing from the data?
    python3 -m gw2api prune     list (or delete) data past its retention age
"""

from __future__ import annotations

import argparse
import shutil
import sys
import threading
from pathlib import Path
from typing import Sequence

from .errors import (
    APIError,
    AuthError,
    EndpointDisabledError,
    GW2Error,
    KeyFailedError,
    MissingPermissionError,
    RateLimitedError,
    SchemaVersionTooOldError,
    TransportError,
)
from .observability import configure_logging
from .settings import (
    DEFAULT_CONFIG_FILENAME,
    EXAMPLE_CONFIG_FILENAME,
    Settings,
    SettingsError,
    example_config,
    find_config_file,
    load_settings,
    write_example_config,
)
from .storage import delete_files, ensure_directories, read_health, retention_candidates
from .sweep import build_runner

OK = "[ ok ]"
BAD = "[fail]"
INFO = "[ -- ]"


# --------------------------------------------------------------------------- #
# Human-readable failures                                                     #
# --------------------------------------------------------------------------- #

def humanise(exc: BaseException) -> tuple[str, str]:
    """Turn any failure into (what went wrong, what to do about it)."""
    if isinstance(exc, SettingsError):
        return exc.problem, exc.remedy or "Check the configuration file against config.example.json."
    if isinstance(exc, MissingPermissionError):
        return (
            "The API key does not have all the permissions your features need.",
            str(exc).split("What to do: ")[-1] if "What to do:" in str(exc) else str(exc),
        )
    if isinstance(exc, KeyFailedError):
        return (
            "The API key was rejected repeatedly and has been marked as failed.",
            "Check the key at https://account.arena.net/applications. If it was deleted "
            "or regenerated, create a new one and put it in your config file.",
        )
    if isinstance(exc, SchemaVersionTooOldError):
        return ("The schema version in your config file is too old.", str(exc))
    if isinstance(exc, RateLimitedError):
        return (
            "The Guild Wars 2 API is rate limiting this computer.",
            "Wait a few minutes and try again. If it keeps happening, something else "
            "on your network is also calling the API - the limit is shared by everything "
            "using the same internet connection.",
        )
    if isinstance(exc, EndpointDisabledError):
        return (
            str(exc),
            "This is ArenaNet's doing, not a fault on your side. Some endpoints have "
            "been switched off for years. Remove it from sweep.endpoints in your config.",
        )
    if isinstance(exc, AuthError) or getattr(exc, "status", None) in (401, 403):
        # Status-driven rather than type-driven: a key rejection that survived
        # every retry arrives as RetriesExhaustedError, and the operator still
        # needs to be told it is about their key.
        return (
            "The Guild Wars 2 API refused the API key.",
            "Check that the key in your config file is complete - they are long and "
            "paste badly from some websites - and that it still exists at "
            "https://account.arena.net/applications. If you recently created it, "
            "give it a minute and try again.",
        )
    if isinstance(exc, TransportError):
        return (
            "Could not reach the Guild Wars 2 API.",
            "Check this computer's internet connection. If the connection is fine, the "
            "API itself may be down - try again in a few minutes.",
        )
    if isinstance(exc, APIError):
        return (str(exc), "If this keeps happening, note the message above and the time it occurred.")
    if isinstance(exc, PermissionError):
        return (str(exc), "")
    if isinstance(exc, GW2Error):
        return (str(exc), "")
    return (f"Something unexpected went wrong: {exc}", "Re-run with --debug to see the technical detail.")


def report_failure(exc: BaseException, *, debug: bool = False) -> int:
    problem, remedy = humanise(exc)
    print(f"\n{BAD} {problem}", file=sys.stderr)
    if remedy:
        print(f"\nWhat to do: {remedy}", file=sys.stderr)
    if debug:
        import traceback
        print("\n--- technical detail ---", file=sys.stderr)
        traceback.print_exc()
    return 1


# --------------------------------------------------------------------------- #
# Commands                                                                    #
# --------------------------------------------------------------------------- #

def _load(args: argparse.Namespace) -> Settings:
    settings = load_settings(args.config)
    ensure_directories(settings)
    configure_logging(
        settings.logging,
        secrets=[settings.api_key] if settings.api_key else [],
    )
    return settings


def cmd_init(args: argparse.Namespace) -> int:
    """Create the config file from the example."""
    target = Path(args.config or DEFAULT_CONFIG_FILENAME)
    example = Path(EXAMPLE_CONFIG_FILENAME)
    if target.exists() and not args.force:
        print(f"{INFO} {target} already exists. Nothing was changed.")
        print(f"       Use --force to overwrite it (your current settings would be lost).")
        return 0
    if example.is_file():
        shutil.copyfile(example, target)
    else:
        write_example_config(target)
    print(f"{OK} Created {target}")
    print()
    print("Next steps:")
    print("  1. Get an API key from https://account.arena.net/applications")
    print(f"  2. Open {target} and replace PASTE-YOUR-API-KEY-HERE with your key")
    print("  3. Run:  python3 -m gw2api check")
    print()
    print(f"{target} is already excluded from version control, so your key stays private.")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Validate everything, in the order it would fail."""
    settings = _load(args)
    print("Configuration")
    for label, value in settings.describe().items():
        print(f"  {label:22} {value}")
    print("\nChecks")
    print(f"  {OK} configuration file is valid")

    client, _ = build_runner(settings)
    problems = 0

    try:
        build = client.game_build(force=True)
        print(f"  {OK} reached the Guild Wars 2 API (game build {build})")
    except GW2Error as exc:
        problems += 1
        problem, remedy = humanise(exc)
        print(f"  {BAD} could not reach the Guild Wars 2 API: {problem}")
        print(f"       {remedy}")
        return 1 if not args.keep_going else problems

    if not settings.has_key:
        print(f"  {INFO} no API key set - public data only (prices, items, recipes)")
        print(f"       Account features need a key; see 'python3 -m gw2api init'.")
    else:
        try:
            info = client.token_info(force=True)
            print(f"  {OK} API key works (named \"{info.name}\", {len(info.permissions)} permissions)")
        except GW2Error as exc:
            problems += 1
            problem, remedy = humanise(exc)
            print(f"  {BAD} {problem}")
            print(f"       {remedy}")
            return 1
        try:
            client.validate_permissions(settings.features)
            print(f"  {OK} the key has every permission your features need")
        except MissingPermissionError as exc:
            problems += 1
            print(f"  {BAD} the key is missing permissions:")
            for line in str(exc).splitlines()[1:]:
                if line.strip():
                    print(f"       {line.strip()}")

    open_gaps = len(client.gaps.open_gaps())
    marker = OK if open_gaps == 0 else INFO
    print(f"  {marker} {open_gaps} unfilled gap(s) in stored data")

    print()
    if problems:
        print(f"{BAD} {problems} problem(s) found - see above.")
        return 1
    print(f"{OK} Everything looks healthy. Start collecting with:  python3 -m gw2api run")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """What it is set up to do, and what it did last."""
    settings = _load(args)
    print("Configuration")
    for label, value in settings.describe().items():
        print(f"  {label:22} {value}")

    health = read_health(settings)
    print("\nLast run")
    if not health:
        print("  Nothing has run yet. Start it with:  python3 -m gw2api run")
        return 0
    print(f"  last checked in        {health.get('checked_at')}")
    print(f"  sweeps completed       {health.get('cycles_completed')}")
    print(f"  requests made          {health.get('requests_made')}")
    print(f"  unfilled gaps          {health.get('open_gaps')}")
    print(f"  API key                {health.get('api_key')}")
    print(f"  game build             {health.get('game_build')}")
    for endpoint, report in (health.get("last_sweeps") or {}).items():
        state = "finished" if report.get("complete") else "did not finish"
        print(f"\n  {endpoint}: {state}")
        print(f"    collected            {report.get('records_collected')} of {report.get('items_requested')}")
        print(f"    missing              {report.get('missing')}")
        print(f"    requests used        {report.get('requests_spent')}")
        print(f"    took                 {report.get('seconds')}s")
        if report.get("output_file"):
            print(f"    written to           {report['output_file']}")
    return 0


def cmd_sweep(args: argparse.Namespace) -> int:
    """One snapshot, now."""
    settings = _load(args)
    client, runner = build_runner(settings)
    reports = runner.run_cycle()
    print()
    for report in reports:
        state = "finished" if report.complete else "did not finish"
        print(f"{OK if report.complete else INFO} {report.endpoint}: {state}")
        print(f"       collected {report.records} of {report.total_ids} "
              f"using {report.requests} requests in {report.seconds:.1f}s")
        if report.missing:
            print(f"       {report.missing} item(s) did not come back and were recorded as gaps")
        if report.output_file:
            print(f"       written to {report.output_file}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Keep collecting until stopped."""
    settings = _load(args)
    client, runner = build_runner(settings)
    stop = threading.Event()
    print(f"{OK} Collecting every {settings.sweep.interval_minutes:g} minutes. Press Ctrl+C to stop.")
    print(f"       Logs: {Path(settings.logging.directory) / 'gw2api.log'}")
    print(f"       Data: {settings.storage.directory}")
    try:
        runner.run_forever(stop=stop, max_cycles=args.cycles)
    except KeyboardInterrupt:
        stop.set()
        print(f"\n{OK} Stopped. Progress was saved - the next run continues where this left off.")
        runner.write_health()
        return 0
    print(f"\n{OK} Finished after {runner.cycles} sweep(s).")
    return 0


def cmd_gaps(args: argparse.Namespace) -> int:
    """What is missing, and why."""
    settings = _load(args)
    client, _ = build_runner(settings)
    gaps = client.gaps.open_gaps(args.endpoint)
    if not gaps:
        print(f"{OK} No unfilled gaps{' for ' + args.endpoint if args.endpoint else ''}.")
        return 0
    print(f"{INFO} {len(gaps)} unfilled gap(s):\n")
    print(f"  {'endpoint':28} {'ids':>10}  {'reason':16} {'tries':>5}  first attempt")
    for gap in gaps[: args.limit]:
        ids = ",".join(gap.ids)[:10] or "(query)"
        print(f"  {gap.endpoint:28} {ids:>10}  {gap.reason.value:16} {gap.attempts:>5}  "
              f"{gap.attempted_at:%Y-%m-%d %H:%M}")
    if len(gaps) > args.limit:
        print(f"  ... and {len(gaps) - args.limit} more (use --limit to see them)")
    print("\nA gap means we looked and got nothing back - it is not a zero. "
          "\nThey are filled automatically when a later sweep succeeds.")
    return 0


def cmd_prune(args: argparse.Namespace) -> int:
    """List - and only on request, delete - data past its retention age."""
    settings = _load(args)
    report = retention_candidates(settings)
    if report.older_than_days is None:
        print(f"{INFO} No retention limit is set, so nothing is ever too old to keep.")
        print("       Set storage.retention_days in your config file to change that.")
        return 0
    if not report.files:
        print(f"{OK} Nothing is older than {report.older_than_days} days.")
        return 0
    print(f"{INFO} {len(report.files)} file(s) older than {report.older_than_days} days "
          f"({report.would_free_mb} MB):")
    for path in report.files[:20]:
        print(f"       {path}")
    if len(report.files) > 20:
        print(f"       ... and {len(report.files) - 20} more")
    if not args.delete:
        print("\nNothing was deleted. Add --delete --yes to remove these files.")
        return 0
    try:
        delete_files(report, settings, confirmed=args.yes)
    except PermissionError as exc:
        return report_failure(exc, debug=args.debug)
    print(f"\n{OK} Deleted {len(report.deleted)} file(s).")
    return 0


def cmd_example(args: argparse.Namespace) -> int:
    """Print the example config (used to regenerate config.example.json)."""
    import json
    print(json.dumps(example_config(), indent=2))
    return 0


# --------------------------------------------------------------------------- #
# Argument parsing                                                            #
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m gw2api",
        description="Collect Guild Wars 2 trading post and account data, without ever "
                    "turning a failed request into a zero.",
    )
    parser.add_argument("--config", help=f"path to the config file (default: {DEFAULT_CONFIG_FILENAME})")
    parser.add_argument("--debug", action="store_true", help="show technical detail on failure")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("init", help="create the config file")
    p.add_argument("--force", action="store_true", help="overwrite an existing config file")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("check", help="check the setup and the API key")
    p.add_argument("--keep-going", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("status", help="show settings and what happened last run")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("sweep", help="collect one snapshot now")
    p.set_defaults(func=cmd_sweep)

    p = sub.add_parser("run", help="keep collecting on the configured schedule")
    p.add_argument("--cycles", type=int, default=None, help="stop after this many sweeps")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("gaps", help="list data that is missing and why")
    p.add_argument("--endpoint", help="only show gaps for this endpoint")
    p.add_argument("--limit", type=int, default=25, help="how many to show (default 25)")
    p.set_defaults(func=cmd_gaps)

    p = sub.add_parser("prune", help="list (or delete) data past its retention age")
    p.add_argument("--delete", action="store_true", help="actually delete the files")
    p.add_argument("--yes", action="store_true", help="confirm the deletion")
    p.set_defaults(func=cmd_prune)

    p = sub.add_parser("example-config", help="print the example configuration")
    p.set_defaults(func=cmd_example)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        print("\nFirst time here? Run:  python3 -m gw2api init")
        return 0
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    except BaseException as exc:  # noqa: BLE001 - the boundary that hides tracebacks
        return report_failure(exc, debug=args.debug)


__all__ = ["main", "build_parser", "humanise"]
