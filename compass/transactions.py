"""Trading-post transactions: the account's own buys, sells, open orders and
delivery box, recorded by the market recorder and read back as a ledger.

Why record them at all: ``commerce/transactions/history`` only reaches back
90 days.  A purchase older than that is gone from the API for good, and with
it the cost basis of whatever is still in the bank.  So this is recorded from
day one, like the market itself.

What is written, every run (``market.transactions_interval_minutes``):

* ``history_buy`` / ``history_sell`` rows for completed transactions **not
  seen before** (each carries the API's transaction id; the same id is never
  written twice, which is what makes merges between PCs idempotent - scope
  spec §4.1);
* ``current_buy`` / ``current_sell`` rows for every open order, and
  ``delivery`` rows for what is waiting in the delivery box - the state at
  that moment;
* an ``area`` row per area saying whether it was read, so a failed read is
  never mistaken for "no orders".

A run that finds nothing new and no change in the open orders writes no
file at all (the schedule still records that it ran), so the archive holds
one small file per *change*, not one per ten minutes.

Privacy (scope spec §7.8): transaction ids stay in the local archive and are
never logged, printed or exported.

Manual entries (vendor trades, forge inputs, player trades, guild bank -
everything the API cannot see, §6.6) live apart in
``state/ledger/manual.jsonl`` and are folded into the same ledger.
"""

from __future__ import annotations

import datetime as _dt
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from gw2api.client import GW2Client
from gw2api.errors import GW2Error
from gw2api.ratelimit import Priority

from .archive import iter_snapshot
from .holdings import area_row
from .manifest import parse_time

TRANSACTION_FEATURES: tuple[str, ...] = ("trading_post_history", "trading_post_current", "delivery_box")
PAGE_SIZE = 200
#: The API keeps 90 days; ids older than this are dropped from the "already seen" set.
KNOWN_DAYS = 100

HISTORY_AREAS = {"history_buy": "commerce/transactions/history/buys",
                 "history_sell": "commerce/transactions/history/sells"}
CURRENT_AREAS = {"current_buy": "commerce/transactions/current/buys",
                 "current_sell": "commerce/transactions/current/sells"}
MANUAL_KINDS = ("bought", "sold", "arrived", "left")


# ------------------------------------------------------------------ fetching --

def _row(kind: str, payload: Mapping[str, Any]) -> dict[str, Any] | None:
    try:
        row: dict[str, Any] = {
            "kind": kind,
            "id": int(payload["id"]),
            "item_id": int(payload["item_id"]),
            "price": int(payload["price"]),
            "quantity": int(payload["quantity"]),
            "created": str(payload.get("created") or ""),
        }
    except (KeyError, TypeError, ValueError):
        return None
    if payload.get("purchased"):
        row["purchased"] = str(payload["purchased"])
    return row


def fetch_transactions(client: GW2Client, *, known: Mapping[str, Mapping[str, str]], priority: Priority = Priority.ACCOUNT_SYNC,
                       request_id: str | None = None) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]], list[str]]:
    """``(rows, newly_seen, problems)``.

    History pages are walked newest-first and stop at the first page holding
    nothing new, so a quiet ten minutes costs two requests.  ``known`` maps
    kind -> {transaction id -> purchased timestamp}; ``newly_seen`` is what to
    add to it.
    """
    rows: list[dict[str, Any]] = []
    problems: list[str] = []
    newly: dict[str, dict[str, str]] = {}
    for kind, endpoint in HISTORY_AREAS.items():
        seen = known.get(kind, {})
        page = 0
        fresh = 0
        try:
            while True:
                result = client.fetch(endpoint, params={"page": page, "page_size": PAGE_SIZE}, priority=priority,
                                      request_id=request_id, use_cache=False, record_gaps=False)
                payload = result.payload if isinstance(result.payload, list) else []
                new_on_page = 0
                for entry in payload:
                    if not isinstance(entry, Mapping):
                        continue
                    row = _row(kind, entry)
                    if row is None or str(row["id"]) in seen or str(row["id"]) in newly.get(kind, {}):
                        continue
                    rows.append(row)
                    newly.setdefault(kind, {})[str(row["id"])] = row.get("purchased") or row["created"]
                    new_on_page += 1
                fresh += new_on_page
                page += 1
                if not payload or new_on_page == 0:
                    break
                if result.page_total is not None and page >= result.page_total:
                    break
                if page >= 500:
                    problems.append(f"{kind}: stopped after 500 pages")
                    break
            rows.append(area_row(kind, True))
        except GW2Error as exc:
            problems.append(f"{kind}: {exc}")
            rows.append(area_row(kind, False, str(exc)))
    for kind, endpoint in CURRENT_AREAS.items():
        try:
            page = 0
            count = 0
            while True:
                result = client.fetch(endpoint, params={"page": page, "page_size": PAGE_SIZE}, priority=priority,
                                      request_id=request_id, use_cache=False, record_gaps=False)
                payload = result.payload if isinstance(result.payload, list) else []
                for entry in payload:
                    if isinstance(entry, Mapping):
                        row = _row(kind, entry)
                        if row is not None:
                            rows.append(row)
                            count += 1
                page += 1
                if not payload or (result.page_total is not None and page >= result.page_total) or page >= 500:
                    break
            rows.append(area_row(kind, True))
        except GW2Error as exc:
            problems.append(f"{kind}: {exc}")
            rows.append(area_row(kind, False, str(exc)))
    try:
        result = client.fetch("commerce/delivery", priority=priority, request_id=request_id, use_cache=False, record_gaps=False)
        payload = result.payload if isinstance(result.payload, Mapping) else {}
        for entry in payload.get("items") or ():
            if isinstance(entry, Mapping) and entry.get("id") is not None:
                rows.append({"kind": "delivery", "item_id": int(entry["id"]), "quantity": int(entry.get("count") or 0)})
        rows.append({"kind": "delivery_coins", "coins": int(payload.get("coins") or 0)})
        rows.append(area_row("delivery", True))
    except GW2Error as exc:
        problems.append(f"delivery: {exc}")
        rows.append(area_row("delivery", False, str(exc)))
    return rows, newly, problems


def prune_known(known: Mapping[str, Mapping[str, str]], now: _dt.datetime) -> dict[str, dict[str, str]]:
    """Drop ids the API can no longer return (older than the 90-day window, with margin)."""
    cutoff = now - _dt.timedelta(days=KNOWN_DAYS)
    out: dict[str, dict[str, str]] = {}
    for kind, ids in known.items():
        kept = {}
        for tid, stamp in ids.items():
            when = parse_time(stamp)
            if when is None or when >= cutoff:
                kept[str(tid)] = str(stamp)
        out[kind] = kept
    return out


def current_fingerprint(rows: Iterable[Mapping[str, Any]]) -> str:
    """What the open orders and the delivery box look like, for change detection."""
    parts = sorted(f"{r['kind']}:{r.get('id', '')}:{r.get('item_id', '')}:{r.get('price', '')}:{r.get('quantity', r.get('coins', ''))}"
                   for r in rows if r.get("kind") in (*CURRENT_AREAS, "delivery", "delivery_coins"))
    return "|".join(parts)


# ------------------------------------------------------------------- ledger --

@dataclass(frozen=True)
class Transaction:
    """One completed or open trade, ours."""

    kind: str                    # history_buy | history_sell | current_buy | current_sell | manual
    item_id: int
    quantity: int
    unit_price: int | None       # copper; None for a manual arrival/departure with no price
    at: _dt.datetime | None      # completed (purchased) for history; created for open orders; manual: when
    source: str                  # "api" | "manual"
    manual_kind: str | None = None   # bought | sold | arrived | left
    note: str = ""
    created: _dt.datetime | None = None
    key: str = ""                # the API id or the manual entry id; never shown

    @property
    def is_buy(self) -> bool:
        return self.kind == "history_buy" or self.manual_kind in ("bought", "arrived")

    @property
    def is_sell(self) -> bool:
        return self.kind == "history_sell" or self.manual_kind in ("sold", "left")

    @property
    def through_trading_post(self) -> bool:
        return self.source == "api"


@dataclass
class Ledger:
    """Everything recorded about the account's own trades, per item."""

    history: dict[int, list[Transaction]] = field(default_factory=dict)
    open_buys: dict[int, list[Transaction]] = field(default_factory=dict)
    open_sells: dict[int, list[Transaction]] = field(default_factory=dict)
    delivery: dict[int, int] = field(default_factory=dict)
    delivery_coins: int = 0
    areas: dict[str, tuple[bool, str | None]] = field(default_factory=dict)
    recorded_since: str | None = None
    current_at: str | None = None
    snapshots: int = 0
    manual_path: Path | None = None

    @property
    def loaded(self) -> bool:
        """Whether the recorder has recorded transactions at all (manual entries do not count)."""
        return self.snapshots > 0

    def area_observed(self, area: str) -> bool | None:
        status = self.areas.get(area)
        return None if status is None else status[0]

    def transactions(self, item_id: int) -> list[Transaction]:
        return sorted(self.history.get(int(item_id), []), key=lambda t: (t.at or _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)))

    def listed(self, item_id: int) -> int:
        return sum(t.quantity for t in self.open_sells.get(int(item_id), []))

    def on_order(self, item_id: int) -> int:
        return sum(t.quantity for t in self.open_buys.get(int(item_id), []))

    def in_delivery(self, item_id: int) -> int:
        return self.delivery.get(int(item_id), 0)

    def since_text(self) -> str:
        return f"recorded since {self.recorded_since[:10]}" if self.recorded_since else "not recorded yet"

    # -- loading ---------------------------------------------------------------

    @classmethod
    def load(cls, archive_dir: str | Path, manual_path: str | Path | None = None) -> "Ledger":
        ledger = cls(manual_path=Path(manual_path) if manual_path else None)
        root = Path(archive_dir) / "market" / "transactions"
        files = sorted(p for p in root.rglob("*.jsonl*") if p.is_file() and not p.name.endswith(".part")) if root.is_dir() else []
        seen: set[tuple[str, int]] = set()
        latest_current: list[dict[str, Any]] = []
        latest_header: dict[str, Any] = {}
        for path in files:
            header, rows, trailer = iter_snapshot(path)
            current: list[dict[str, Any]] = []
            areas: dict[str, tuple[bool, str | None]] = {}
            for row in rows:
                kind = row.get("kind")
                if kind == "area":
                    areas[str(row.get("area"))] = (bool(row.get("observed")), row.get("error"))
                elif kind in HISTORY_AREAS:
                    try:
                        key = (str(kind), int(row["id"]))
                    except (KeyError, TypeError, ValueError):
                        continue
                    if key in seen:
                        continue
                    seen.add(key)
                    ledger.history.setdefault(int(row["item_id"]), []).append(Transaction(
                        kind=str(kind), item_id=int(row["item_id"]), quantity=int(row["quantity"]),
                        unit_price=int(row["price"]), at=parse_time(row.get("purchased") or row.get("created")),
                        source="api", created=parse_time(row.get("created")), key=str(row["id"])))
                else:
                    current.append(row)
            if not trailer.get("complete", False):
                continue
            ledger.snapshots += 1
            if ledger.recorded_since is None:
                ledger.recorded_since = header.get("started_at")
            if any(r.get("kind") in (*CURRENT_AREAS, "delivery", "delivery_coins") for r in current) or areas:
                latest_current, latest_header = current, header
                for area, status in areas.items():
                    ledger.areas[area] = status
        for row in latest_current:
            kind = row.get("kind")
            try:
                if kind in CURRENT_AREAS:
                    target = ledger.open_buys if kind == "current_buy" else ledger.open_sells
                    target.setdefault(int(row["item_id"]), []).append(Transaction(
                        kind=str(kind), item_id=int(row["item_id"]), quantity=int(row["quantity"]),
                        unit_price=int(row["price"]), at=parse_time(row.get("created")), source="api",
                        created=parse_time(row.get("created")), key=str(row.get("id", ""))))
                elif kind == "delivery":
                    ledger.delivery[int(row["item_id"])] = ledger.delivery.get(int(row["item_id"]), 0) + int(row["quantity"])
                elif kind == "delivery_coins":
                    ledger.delivery_coins = int(row.get("coins") or 0)
            except (KeyError, TypeError, ValueError):
                continue
        ledger.current_at = latest_header.get("started_at")
        if ledger.manual_path is not None:
            for entry in read_manual(ledger.manual_path):
                ledger.history.setdefault(entry.item_id, []).append(entry)
        return ledger


# ------------------------------------------------------------ manual entries --

def read_manual(path: Path) -> list[Transaction]:
    if not path.is_file():
        return []
    out = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
                if row.get("kind") not in MANUAL_KINDS:
                    continue
                price = row.get("unit_price")
                out.append(Transaction(kind="manual", item_id=int(row["item_id"]), quantity=int(row["quantity"]),
                                       unit_price=int(price) if price is not None else None,
                                       at=parse_time(row.get("when")) or parse_time(row.get("entered_at")),
                                       source="manual", manual_kind=str(row["kind"]), note=str(row.get("note") or ""),
                                       key=str(row.get("id") or "")))
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                continue
    return out


def add_manual(path: Path, *, item_id: int, kind: str, quantity: int, unit_price: int | None, when: _dt.datetime,
               note: str = "") -> dict[str, Any]:
    """Append one manual entry.  Nothing here ever edits or deletes an earlier line."""
    if kind not in MANUAL_KINDS:
        raise ValueError(f"kind must be one of {', '.join(MANUAL_KINDS)}")
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    row = {"id": uuid.uuid4().hex, "item_id": int(item_id), "kind": kind, "quantity": int(quantity),
           "unit_price": None if unit_price is None else int(unit_price), "when": when.isoformat(),
           "note": note, "entered_at": _dt.datetime.now(tz=_dt.timezone.utc).isoformat()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")
    return row


__all__ = ["fetch_transactions", "prune_known", "current_fingerprint", "Transaction", "Ledger", "read_manual",
           "add_manual", "TRANSACTION_FEATURES", "MANUAL_KINDS", "KNOWN_DAYS"]
