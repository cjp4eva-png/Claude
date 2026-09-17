"""DEDICATED-PC folds in what the other PCs wrote down, once a minute.

Step 6, block 3, section 4.  A window on another PC never writes his master files: it
writes what it changed to its own journal and publishes that journal to the mirror at
``peers/<MACHINE>/changes.jsonl`` (see ``compass.records`` and ``compass.local_copy``).

Here, beside the recorder's other jobs, every peer journal is read and the lines above
the last merged seq for that machine are applied to his files on this PC by the same
rule as any other write: lock, read, merge, write.  Every applied line is logged in
plain words - "merged from CHINO-DESKTOP: project Aurora priority High -> Low (changed
14:31)" - and what has been merged is published as ``owner/merged.json``, so a viewer
can count what is still waiting and trim its journal.
"""

from __future__ import annotations

import datetime as _dt
import json
from pathlib import Path
from typing import Any, Callable

from gw2api.observability import fields
from gw2api.storage import write_json_atomically

from . import nas, records
from .publish import PEERS_DIRNAME, published_root

#: Where this PC writes down what it has merged, and where it is published.
MERGED_DIRNAME = "peers"
MERGED_FILENAME = "merged.json"


def merged_path(settings: Any) -> Path:
    return Path(settings.storage.state_directory) / MERGED_DIRNAME / MERGED_FILENAME


def read_merged(settings: Any) -> dict[str, Any]:
    try:
        said = json.loads(merged_path(settings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def _now() -> _dt.datetime:
    from gw2api.clock import utc_now

    return utc_now()


class PeerMerge:
    """One pass of the merge job, and the words for the health file."""

    def __init__(self, settings: Any, *, log: Any, now: Callable[[], _dt.datetime] | None = None) -> None:
        self.settings = settings
        self.log = log
        self.now = now or _now
        self.root = published_root(settings)
        self.state = Path(settings.storage.state_directory)
        self.merged: dict[str, Any] = read_merged(settings)
        self.last_words = ""

    # -- one pass -----------------------------------------------------------------

    def look(self) -> dict[str, Any]:
        """Read every peer's journal and apply what is new.  Raises nothing."""
        said: dict[str, Any] = {"machines": {}, "applied": 0, "skipped": 0}
        if self.root is None:
            return said
        mine = records.machine_now()
        try:
            folders = nas.look(self.root / PEERS_DIRNAME,
                               lambda p: sorted(f.name for f in Path(p).iterdir() if f.is_dir()), seconds=10)
        except OSError:
            return said                                   # the NAS is not answering; nothing is lost
        machines = (self.merged.setdefault("machines", {}))
        for machine in folders:
            if machine.upper() == mine.upper():
                continue
            path = self.root / PEERS_DIRNAME / machine / records.JOURNAL_FILENAME
            known = int((machines.get(machine) or {}).get("seq") or 0)
            try:
                lines = nas.look(path, lambda p: records.read_journal(p, after=known), seconds=30)
            except OSError:
                continue
            applied = skipped = 0
            for line in lines:
                try:
                    words = records.apply_line(self.state, line, settings=self.settings, log=self.log)
                except Exception as exc:  # noqa: BLE001 - one line is never why the job stops
                    self.log.warning("a change from %s could not be applied %s", machine,
                                     fields(seq=line.get("seq"), error=f"{exc.__class__.__name__}: {exc}"))
                    skipped += 1
                    continue
                if words:
                    self.log.info("merged from %s: %s", machine, words)
                    applied += 1
                else:
                    skipped += 1
                machines[machine] = {"seq": int(line.get("seq") or known),
                                     "merged_at": self.now().isoformat()}
            if lines:
                said["machines"][machine] = {"lines": len(lines), "applied": applied, "skipped": skipped,
                                             "seq": int((machines.get(machine) or {}).get("seq") or 0)}
                said["applied"] += applied
                said["skipped"] += skipped
                self.log.info("merged %s", fields(machine=machine, lines=len(lines), applied=applied,
                                                  skipped=skipped))
        self.merged["written_at"] = self.now().isoformat()
        self.merged["what"] = ("What this PC has folded in from the other PCs' journals: the last line of "
                               "each machine's journal it has merged, and when.")
        try:
            merged_path(self.settings).parent.mkdir(parents=True, exist_ok=True)
            write_json_atomically(merged_path(self.settings), self.merged)
        except OSError as exc:
            self.log.warning("what was merged could not be written down %s", fields(error=str(exc)))
        self.last_words = self.words(said)
        return said

    def words(self, said: dict[str, Any] | None = None) -> str:
        """"merged 2 change(s) from CHINO-DESKTOP", or "nothing waiting"."""
        said = said or {}
        by_machine = said.get("machines") or {}
        if not by_machine:
            return "nothing waiting from another PC"
        return " · ".join(f"merged {row.get('applied', 0)} change(s) from {machine}"
                          for machine, row in by_machine.items())

    def to_health(self) -> dict[str, Any]:
        return {"words": self.last_words or "nothing waiting from another PC",
                "machines": (self.merged.get("machines") or {}),
                "written_at": self.merged.get("written_at")}


def waiting_for_this_pc(settings: Any, machine: str) -> list[dict[str, Any]]:
    """What that PC has written down that this one has not merged (read on the mirror)."""
    root = published_root(settings)
    if root is None:
        return []
    known = int(((read_merged(settings).get("machines") or {}).get(machine) or {}).get("seq") or 0)
    path = root / PEERS_DIRNAME / machine / records.JOURNAL_FILENAME
    try:
        return nas.look(path, lambda p: records.read_journal(p, after=known), seconds=10)
    except OSError:
        return []


__all__ = ["PeerMerge", "read_merged", "merged_path", "waiting_for_this_pc", "MERGED_DIRNAME", "MERGED_FILENAME"]
