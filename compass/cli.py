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

import argparse
import json
from dataclasses import replace
from pathlib import Path
from typing import Sequence

from gw2api.cli import BAD, INFO, OK, report_failure
from gw2api.client import GW2Client
from gw2api.observability import configure_logging
from gw2api.storage import ensure_directories
from gw2api.settings import (
    DEFAULT_CONFIG_DIR,
    DEFAULT_CONFIG_FILENAME,
    Settings,
    example_config,
    expand_path,
    load_settings,
)

from .http import HttpClient
from .manifest import parse_time
from .pipeline import ReferenceStore, RefreshOutcome
from .sources import all_sources

LOG_FILENAME = "compass.log"


def _load(args: argparse.Namespace) -> tuple[Settings, ReferenceStore]:
    settings = load_settings(args.config)
    # These commands print their own plain-English summary; the log file keeps
    # the detailed record.  Echoing every log line as well would bury the summary.
    configure_logging(
        replace(settings.logging, console=False),
        secrets=[settings.api_key] if settings.api_key else [],
        filename=LOG_FILENAME,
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
    return settings, ReferenceStore(settings, all_sources(settings, client_provider, http))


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


def cmd_status(args: argparse.Namespace) -> int:
    settings, store = _load(args)
    print("Reference data")
    print(f"  reference folder       {store.root}")
    print(f"  hand-loaded files      {settings.reference.local_files_directory}")
    print(f"  manifest               {store.manifest.path}"
          f"{'' if store.manifest.path.is_file() else '  (not created yet - run refresh)'}")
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
            cadence = (f"refresh every {row['cadence_days']:g} day(s)" if row["cadence_days"] > 0
                       else "refreshes when the game updates" if row["group"] == "api"
                       else "pinned - refreshes only with --force")
            print(f"       version {row.get('version') or '-'}  |  loaded {_when(row.get('fetched_at'))}"
                  f"  |  checked {_when(row.get('last_verified'))}"
                  f"  |  {cadence}"
                  f"{'' if row['auto_adopt'] else '  |  changes need review'}")
            print(f"       {_counts(row.get('record_counts') or {})}")
        if row.get("failure_reason"):
            print(f"       last problem: {row['failure_reason']}")
        pending = row.get("pending")
        if pending:
            print(f"       waiting for review: version {pending.get('upstream_version') or '-'} fetched "
                  f"{_when(pending.get('fetched_at'))} - run 'python -m compass review {row['source']}'")
    print()
    if attention == 0:
        print(f"{OK} All {len(rows)} reference sources are loaded and current.")
    else:
        print(f"{INFO} {attention} of {len(rows)} sources need attention (see above).")
    return 0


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
        print(f"{BAD} {len(problems)} source(s) could not be refreshed. The copies already loaded "
              f"(if any) are still in use. See {Path(store.settings.logging.directory) / LOG_FILENAME}.")
        return 1
    if held:
        print(f"{INFO} {len(held)} update(s) held back for review: "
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
# Wiring                                                                      #
# --------------------------------------------------------------------------- #

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m compass",
        description="GW2 Compass reference data: load, refresh, review.",
    )
    parser.add_argument("--config", help=f"path to the settings file (default: {DEFAULT_CONFIG_FILENAME} "
                                          f"in the current folder or in {DEFAULT_CONFIG_DIR})")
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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        print("\nFirst time here? Run:  python -m compass init")
        return 0
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    except BaseException as exc:  # noqa: BLE001 - the boundary that hides tracebacks
        return report_failure(exc, debug=args.debug)


__all__ = ["main", "build_parser"]
