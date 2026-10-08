"""The window reads the account itself, on the PC he plays on (block 18, section 5 (c)).

His proposal of 24 September 06:27: the window on the PC he plays on holds the
key.  Until now a drop heard on CHINO-DESKTOP waited for DEDICATED-PC's recorder
to read the account - every ten minutes, then published, then copied - before it
could be confirmed.  Now, on a PC that only views and has a key, while the game
runs here, the window reads the account every five minutes, and once more a
minute after the first drop heard since its last read (at most one such extra
read in five minutes): the same reads the recorder's holdings run makes - the
characters once, then the holdings and the fast half of the account - written in
the same two file shapes under this PC's own state:

    state/own-reads/<MACHINE>/holdings/<UTC date>/
    state/own-reads/<MACHINE>/account/<UTC date>/

Plain files of this PC: never under storage.directory (the mirror's copy), never
merged, never published, and kept ``storage.raw_days`` days - the old day folders
go through the archive diet's own guard (compass/archive_diet.py).  Its own
client, with a small budget (a burst of 20, one a second): this PC shares the
home network's one address with the recorder's 300.  What the last read did is
state/own-reads/<MACHINE>/last-read.json (at, ok, reason).  The recorder on
DEDICATED-PC stays the only one that writes the archive; on DEDICATED-PC the
window reads nothing itself.

Since block 53 (his "COMPASS NEEDS TO BE SELF SUFFICIENT FOR ALL PCS, IF IM AWAY
MY PROJECTS STILL NEED TO UPDATE" of 7 October) these reads are what the plans
stand on whenever they are the newest this PC can see (``AccountState.load``'s
``own``), the Refresh control on the Projects screen reads through them, and
the window also reads every ten minutes - the recorder's cycle - whenever the
published read it can see is older than ten minutes or the NAS is not answering,
whether the game runs here or not.  One reader on one PC: the press and the
cycle take the same lock.
"""

from __future__ import annotations

import datetime as _dt
import json
import threading
from pathlib import Path
from typing import Any, Callable

OWN_DIRNAME = "own-reads"
KINDS = ("holdings", "account", "transactions")
LAST_READ = "last-read.json"
#: A read every five minutes while the game runs here...
EVERY_SECONDS = 300.0
#: ...and one a minute after the first drop heard since the last read.
AFTER_A_DROP_SECONDS = 60.0
#: How often the thread looks at the clock.
LOOK_SECONDS = 5.0
#: The Drops tab's subline, appended to its second half (section 5 (c)).
READ_WORDS = " · this PC reads your account itself, last at {clock}"
FAILED_WORDS = " · the account could not be read at {clock}: {words}"
#: Why a read was taken, for the log and the file.
EVERY_FIVE, AFTER_A_DROP = "every five minutes", "a minute after a drop"
#: The ten-minute cycle of a PC on its own (block 53, section 4): the recorder's cycle, whenever the published read
#: this PC can see is older than that or the NAS does not answer.
EVERY_TEN_SECONDS = 600.0
PUBLISHED_OLD = "every ten minutes: the published read is older than ten minutes"
NAS_AWAY = "every ten minutes: the NAS is not answering"
ON_ITS_OWN = (PUBLISHED_OLD, NAS_AWAY)
#: The Refresh control on the Projects screen, on whatever PC pressed it (block 53, section 2).
PRESSED = "the Refresh control on the Projects screen"
#: The health page's row for this PC's window while it reads on its own cycle (block 53, section 4).
CYCLE_WORDS = "reads its own account every 10 min"


def utc_now() -> _dt.datetime:
    return _dt.datetime.now(tz=_dt.timezone.utc)


def own_root(state_dir: str | Path, machine: str) -> Path:
    return Path(state_dir) / OWN_DIRNAME / str(machine).upper()


def own_account_root(settings: Any) -> Path | None:
    """This PC's own reads, where the account is read beside the archive (block 53, section 3): on a PC that only
    views; None on the recording PC, whose window writes the archive itself."""
    from .processes import machine_name
    from .viewer import is_viewer

    return own_root(settings.storage.state_directory, machine_name()) if is_viewer(settings) else None


def cycle_words(last: dict[str, Any], now: _dt.datetime | None = None) -> str:
    """"reads its own account every 10 min" while this PC's window reads on its own ten-minute cycle - its last read
    taken by that cycle, within two of its turns - else "" (block 53, section 4)."""
    if str(last.get("why") or "") not in ON_ITS_OWN:
        return ""
    try:
        at = _dt.datetime.fromisoformat(str(last.get("at")).replace("Z", "+00:00"))
    except ValueError:
        return ""
    now = now or utc_now()
    return CYCLE_WORDS if (now - at).total_seconds() <= 2 * EVERY_TEN_SECONDS + 60 else ""


def _clock(stamp: Any) -> str:
    try:
        at = _dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return ""
    return at.astimezone().strftime("%H:%M:%S")


def read_last(root: str | Path) -> dict[str, Any]:
    try:
        said = json.loads((Path(root) / LAST_READ).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return said if isinstance(said, dict) else {}


def words(last: dict[str, Any]) -> str:
    """The clause the Drops tab's subline carries, or "" before the first read."""
    if not last.get("at"):
        return ""
    if last.get("ok"):
        return READ_WORDS.format(clock=_clock(last["at"]))
    return FAILED_WORDS.format(clock=_clock(last["at"]), words=str(last.get("reason") or "?"))


class OwnReads:
    """This PC's own reads of the account, on its own thread while the window is open."""

    def __init__(self, settings: Any, machine: str, *, key: Callable[[], str | None],
                 game_running: Callable[[], bool], now: Callable[[], _dt.datetime] = utc_now,
                 log: Any = None, transport: Any = None, on_read: Callable[[], None] | None = None,
                 published: Callable[[], tuple[_dt.datetime | None, bool]] | None = None) -> None:
        self.settings = settings
        self.machine = str(machine).upper()
        self.root = own_root(settings.storage.state_directory, self.machine)
        self.key = key
        self.game_running = game_running
        self.now = now
        self.log = log
        self.transport = transport
        self.on_read = on_read
        #: When the newest published read this PC can see was taken, and whether the NAS answers (block 53, 4).
        self.published = published
        self._lock = threading.Lock()
        #: One reader on this PC: the Refresh control and the cycle never read at once (block 53, sections 2, 4).
        self.reading = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        #: When the last read was taken (whatever it found), and the last extra one.
        self.last_at: _dt.datetime | None = None
        self.last_extra_at: _dt.datetime | None = None
        #: The first drop heard since the last read.
        self.drop_at: _dt.datetime | None = None
        self.reads = 0
        #: The trades this window has read, by kind and id, so the next read asks
        #: only for what is new (the recorder keeps its own the same way).
        self._known_trades: dict[str, dict[str, str]] = {}
        last = read_last(self.root)
        try:
            self.last_at = _dt.datetime.fromisoformat(str(last["at"])) if last.get("at") else None
        except ValueError:
            self.last_at = None

    # -- when -----------------------------------------------------------------------

    def heard_a_drop(self, at: _dt.datetime | None = None) -> None:
        with self._lock:
            if self.drop_at is None:
                self.drop_at = at or self.now()

    def due(self, now: _dt.datetime | None = None) -> str:
        """Why a read is due now, or "" - never without a key.  While the game runs here: every five minutes, and a
        minute after a drop.  Whether it runs or not: every ten minutes while the published read this PC can see is
        older than ten minutes or the NAS is not answering (block 53, section 4)."""
        now = now or self.now()
        if not (self.key() or "").strip():
            return ""
        with self._lock:
            last, extra, drop = self.last_at, self.last_extra_at, self.drop_at
        if self.game_running():
            if last is None or (now - last).total_seconds() >= EVERY_SECONDS:
                return EVERY_FIVE
            if drop is not None and (now - drop).total_seconds() >= AFTER_A_DROP_SECONDS \
                    and (extra is None or (now - extra).total_seconds() >= EVERY_SECONDS):
                return AFTER_A_DROP
        if last is not None and (now - last).total_seconds() < EVERY_TEN_SECONDS:
            return ""
        return self.on_its_own(now)

    def on_its_own(self, now: _dt.datetime | None = None) -> str:
        """Why this PC reads on its own ten-minute cycle now, or "": the published read it can see is older than ten
        minutes, or the NAS is not answering (block 53, section 4)."""
        if self.published is None:
            return ""
        now = now or self.now()
        try:
            at, answering = self.published()
        except Exception:                            # noqa: BLE001 - a look that failed is a NAS that did not answer
            return NAS_AWAY
        if not answering:
            return NAS_AWAY
        if at is None or (now - at).total_seconds() > EVERY_TEN_SECONDS:
            return PUBLISHED_OLD
        return ""

    def next_at(self, now: _dt.datetime | None = None) -> _dt.datetime | None:
        """When this PC's next own read is due while a cycle of its own runs (the game here, or the published read
        old or the NAS away), else None - for the account line's "next read at HH:MM" (block 53, section 5)."""
        now = now or self.now()
        if not (self.key() or "").strip():
            return None
        with self._lock:
            last = self.last_at
        if self.game_running():
            return now if last is None else max(now, last + _dt.timedelta(seconds=EVERY_SECONDS))
        if self.on_its_own(now):
            return now if last is None else max(now, last + _dt.timedelta(seconds=EVERY_TEN_SECONDS))
        return None

    def tick(self, now: _dt.datetime | None = None) -> dict[str, Any] | None:
        now = now or self.now()
        why = self.due(now)
        if not why:
            return None
        return self.read_now(why, now)

    # -- the read --------------------------------------------------------------------

    def refusal(self) -> str:
        """Why this PC's own reads may not be written where they would go, or ""."""
        from .archive_diet import _inside, places_never_touched

        if _inside(self.root, self.settings.storage.directory):
            return f"{self.root} is inside the archive this PC reads ({self.settings.storage.directory})"
        for place, what in places_never_touched(self.settings):
            if _inside(self.root, place):
                return f"{self.root} is inside {what} ({place})"
        return ""

    def read_now(self, why: str = EVERY_FIVE, now: _dt.datetime | None = None) -> dict[str, Any]:
        """One read, under the one reader's lock: a press of the Refresh control while the cycle reads waits for it,
        then reads (block 53, sections 2 and 4)."""
        with self.reading:
            return self._read_now(why, now)

    def _read_now(self, why: str, now: _dt.datetime | None) -> dict[str, Any]:
        from gw2api.errors import GW2Error
        from gw2api.provenance import new_request_id

        from .account import FAST_AREAS, fetch_account_rows, fetch_characters
        from .archive import SnapshotWriter
        from .holdings import fetch_holdings
        from .keyrows import _api_words, small_client

        now = now or self.now()
        with self._lock:
            self.last_at = now
            if why == AFTER_A_DROP:
                self.last_extra_at = now
            self.drop_at = None
        refused = self.refusal()
        if refused:
            return self._said(now, ok=False, reason=refused, why=why)
        client = small_client(self.settings, self.key(), transport=self.transport)
        run_id = new_request_id()
        try:
            characters = fetch_characters(client)
        except GW2Error as exc:
            return self._said(now, ok=False, reason=_api_words(exc), why=why)
        rows, problems = fetch_holdings(client, characters=characters)
        account_rows, more = fetch_account_rows(client, characters=characters, areas=FAST_AREAS)
        problems = list(problems) + list(more)
        # ...and his trades: the history of fills and sales and the delivery box,
        # so a thing picked up out of the delivery box settles within a minute on
        # the PC he plays on (block 19, section 5d).
        trades, trade_problems = self._read_trades(client, run_id)
        problems += trade_problems
        if not rows:
            return self._said(now, ok=False, reason="; ".join(problems) or "the read came back empty", why=why)
        header = {"tool": "compass", "kind": "holdings", "scope": "holdings", "request_id": run_id,
                  "started_at": now.isoformat(), "machine": self.machine,
                  "asked_by": f"the window on {self.machine}, {why}"}
        for kind, written in (("holdings", rows), ("account", account_rows), ("transactions", trades)):
            writer = SnapshotWriter.start(self.root, kind, run_id, now.astimezone(_dt.timezone.utc),
                                          compress=True)
            writer.write_header({**header, "kind": kind})
            writer.write_rows(written)
            writer.finish({"records": len(written), "problems": problems,
                           "finished_at": utc_now().isoformat()})
        self.reads += 1
        said = self._said(now, ok=True, reason="; ".join(problems), why=why,
                          trades=bool(trades) and not trade_problems)
        self.clear_old_days(now)
        if self.on_read is not None:
            try:
                self.on_read()
            except Exception as exc:                 # noqa: BLE001 - never the read's problem
                if self.log is not None:
                    self.log.warning("after this PC's own read: %s", exc)
        return said

    def _read_trades(self, client: Any, run_id: str) -> tuple[list[dict[str, Any]], list[str]]:
        """The trades as the recorder's transactions job reads them - only what is
        new since this window's last read, and the open orders and delivery box."""
        from .transactions import fetch_transactions

        try:
            rows, newly, problems = fetch_transactions(client, known=self._known_trades, request_id=run_id)
        except Exception as exc:                     # noqa: BLE001 - the rest of the read stands
            return [], [f"trades: {exc}"]
        for kind, seen in newly.items():
            self._known_trades.setdefault(kind, {}).update(seen)
        return rows, list(problems)

    def _said(self, now: _dt.datetime, *, ok: bool, reason: str, why: str, trades: bool = False) -> dict[str, Any]:
        from gw2api.storage import write_json_atomically

        said = {"at": now.isoformat(), "ok": ok, "reason": reason, "why": why, "trades": trades}
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            write_json_atomically(self.root / LAST_READ, said)
        except OSError as exc:
            if self.log is not None:
                self.log.warning("this PC's own read could not be written down: %s", exc)
        if self.log is not None:
            self.log.info("own read ok=%s why=%s%s", ok, why, f" reason={reason}" if reason and not ok else "")
        return said

    def last(self) -> dict[str, Any]:
        return read_last(self.root)

    def words(self) -> str:
        return words(self.last())

    # -- the old days ------------------------------------------------------------------

    def clear_old_days(self, now: _dt.datetime | None = None) -> list[str]:
        """Day folders older than storage.raw_days go, through the diet's own guard:
        only under state/own-reads/<MACHINE>."""
        from .archive_diet import _day, places_never_touched, refusal, remove_folder

        keep = getattr(self.settings.storage, "raw_days", None)
        if keep is None:
            return []
        today = (now or self.now()).astimezone(_dt.timezone.utc).date()
        gone: list[str] = []
        for kind in KINDS:
            folder_of = self.root / kind
            try:
                days = sorted(p for p in folder_of.iterdir() if p.is_dir())
            except OSError:
                continue
            for day in days:
                parsed = _day(day.name)
                if parsed is None or (today - parsed).days <= keep:
                    continue
                why = refusal(day, root=self.root, kinds=KINDS, today=today, keep_days=keep,
                              never=[*places_never_touched(self.settings),
                                     (str(self.settings.storage.directory), "the archive this PC reads")])
                if why:
                    if self.log is not None:
                        self.log.warning("own reads refused to remove %s: %s", day, why)
                    continue
                try:
                    remove_folder(day)
                    gone.append(f"{kind}/{day.name}")
                except OSError as exc:
                    if self.log is not None:
                        self.log.warning("own reads could not remove %s: %s", day, exc)
        return gone

    # -- the thread ----------------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="compass-own-reads", daemon=True)
        self._thread.start()

    def stop(self, wait: float = 5.0) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(wait)

    def _run(self) -> None:
        while not self._stop.wait(LOOK_SECONDS):
            try:
                self.tick()
            except Exception as exc:                 # noqa: BLE001 - the window stays open
                if self.log is not None:
                    self.log.warning("this PC's own read failed: %s", exc)


__all__ = ["OwnReads", "own_root", "own_account_root", "read_last", "words", "cycle_words", "OWN_DIRNAME", "KINDS",
           "LAST_READ", "EVERY_SECONDS", "AFTER_A_DROP_SECONDS", "READ_WORDS", "FAILED_WORDS", "EVERY_FIVE",
           "AFTER_A_DROP", "EVERY_TEN_SECONDS", "PUBLISHED_OLD", "NAS_AWAY", "ON_ITS_OWN", "PRESSED", "CYCLE_WORDS"]
