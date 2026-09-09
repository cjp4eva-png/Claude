"""Gap recording: a failed fetch produces a recorded gap, not an absent row.

This is the module the rest of the design exists to protect.  Three states must
stay distinguishable downstream, and a naive store collapses them into one:

* **observed value** - we looked and saw X
* **known gap**      - we looked at time T and got nothing
* **never looked**   - no record at all

Valuation treats a gap as *unknown*, never as zero, and any path crossing a gap
inherits reduced confidence.

Granularity: gaps are recorded **per id** where ids are involved.  Downstream
asks "do I have a price for item 12345?", which is a per-id question; a gap row
covering 200 ids at once cannot answer it without a scan.  ``request_id`` ties
the per-id rows of one sweep back together.
"""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable, Mapping, Sequence


class GapReason(str, Enum):
    """Why the fetch produced nothing.  An open set - unknown values are kept."""

    PARTIAL_206 = "206_partial"
    TIMEOUT = "timeout"
    SERVER_ERROR = "5xx"
    DISABLED = "disabled"
    RATE_LIMITED = "rate_limited"
    AUTH = "403"
    BAD_REQUEST = "400"
    NOT_FOUND = "404"
    RETRIES_EXHAUSTED = "retries_exhausted"

    @classmethod
    def from_status(cls, status: int | None) -> "GapReason":
        if status is None:
            return cls.TIMEOUT
        if status == 206:
            return cls.PARTIAL_206
        if status == 429:
            return cls.RATE_LIMITED
        if status == 503:
            return cls.DISABLED
        if status == 403:
            return cls.AUTH
        if status == 400:
            return cls.BAD_REQUEST
        if status == 404:
            return cls.NOT_FOUND
        if 500 <= status < 600:
            return cls.SERVER_ERROR
        return cls.SERVER_ERROR


@dataclass
class Gap:
    """One recorded hole in the data."""

    endpoint: str
    reason: GapReason
    attempted_at: _dt.datetime
    ids: tuple[str, ...] = ()
    query: Mapping[str, Any] | None = None
    http_status: int | None = None
    attempts: int = 1
    resolved_at: _dt.datetime | None = None
    request_id: str = ""
    schema_version: str = ""
    detail: str | None = None
    gap_id: int | None = field(default=None, compare=False)

    @property
    def is_open(self) -> bool:
        return self.resolved_at is None

    @property
    def key(self) -> tuple[str, tuple[str, ...], str]:
        """Identity for de-duplication: same endpoint, same ids, same query."""
        return (self.endpoint, self.ids, json.dumps(self.query, sort_keys=True) if self.query else "")

    def to_dict(self) -> dict[str, Any]:
        return {
            "gap_id": self.gap_id,
            "endpoint": self.endpoint,
            "ids": list(self.ids),
            "query": dict(self.query) if self.query else None,
            "attempted_at": self.attempted_at.isoformat(),
            "http_status": self.http_status,
            "reason": self.reason.value if isinstance(self.reason, GapReason) else str(self.reason),
            "attempts": self.attempts,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
            "request_id": self.request_id,
            "schema_version": self.schema_version,
            "detail": self.detail,
        }


def _norm_ids(ids: Iterable[Any] | None) -> tuple[str, ...]:
    return tuple(str(i) for i in ids) if ids else ()


class GapStore(ABC):
    """Where gaps live.  Two implementations ship; the interface is the point."""

    @abstractmethod
    def record(self, gap: Gap) -> Gap:
        """Record a gap, or bump ``attempts`` on the matching open one."""

    @abstractmethod
    def resolve(
        self, endpoint: str, ids: Iterable[Any], at: _dt.datetime
    ) -> list[Gap]:
        """Mark gaps for these ids resolved.  Both records are retained."""

    @abstractmethod
    def open_gaps(self, endpoint: str | None = None) -> list[Gap]:
        """Every unresolved gap, optionally for one endpoint."""

    @abstractmethod
    def all_gaps(self, endpoint: str | None = None) -> list[Gap]:
        """Every gap ever recorded, resolved or not."""

    # -- convenience, shared by both backends -------------------------------

    def record_ids(
        self,
        endpoint: str,
        ids: Iterable[Any],
        *,
        reason: GapReason,
        attempted_at: _dt.datetime,
        http_status: int | None = None,
        request_id: str = "",
        schema_version: str = "",
        detail: str | None = None,
    ) -> list[Gap]:
        """Record one gap per id - the granularity downstream actually queries."""
        return [
            self.record(
                Gap(
                    endpoint=endpoint,
                    reason=reason,
                    attempted_at=attempted_at,
                    ids=(str(one),),
                    http_status=http_status,
                    request_id=request_id,
                    schema_version=schema_version,
                    detail=detail,
                )
            )
            for one in ids
        ]

    def is_gap(self, endpoint: str, id_: Any) -> bool:
        """True if this id is a known open hole rather than merely unfetched."""
        target = str(id_)
        return any(target in gap.ids for gap in self.open_gaps(endpoint))

    def open_ids(self, endpoint: str) -> set[str]:
        out: set[str] = set()
        for gap in self.open_gaps(endpoint):
            out.update(gap.ids)
        return out


class InMemoryGapStore(GapStore):
    """Default store.  Fine for a process; use SQLite to survive a restart."""

    def __init__(self) -> None:
        self._gaps: list[Gap] = []
        self._lock = threading.RLock()
        self._next_id = 1

    def record(self, gap: Gap) -> Gap:
        with self._lock:
            for existing in self._gaps:
                if existing.is_open and existing.key == gap.key:
                    existing.attempts += 1
                    existing.attempted_at = gap.attempted_at
                    existing.http_status = gap.http_status
                    existing.reason = gap.reason
                    existing.request_id = gap.request_id or existing.request_id
                    existing.detail = gap.detail or existing.detail
                    return existing
            gap.gap_id = self._next_id
            self._next_id += 1
            self._gaps.append(gap)
            return gap

    def resolve(self, endpoint: str, ids: Iterable[Any], at: _dt.datetime) -> list[Gap]:
        wanted = set(_norm_ids(ids))
        resolved: list[Gap] = []
        with self._lock:
            for gap in self._gaps:
                if gap.is_open and gap.endpoint == endpoint and gap.ids and set(gap.ids) <= wanted:
                    gap.resolved_at = at
                    resolved.append(gap)
        return resolved

    def open_gaps(self, endpoint: str | None = None) -> list[Gap]:
        with self._lock:
            return [
                g for g in self._gaps
                if g.is_open and (endpoint is None or g.endpoint == endpoint)
            ]

    def all_gaps(self, endpoint: str | None = None) -> list[Gap]:
        with self._lock:
            return [g for g in self._gaps if endpoint is None or g.endpoint == endpoint]


class SQLiteGapStore(GapStore):
    """Durable store.  A gap that does not survive a restart is not a fact."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS gaps (
        gap_id         INTEGER PRIMARY KEY AUTOINCREMENT,
        endpoint       TEXT    NOT NULL,
        ids            TEXT    NOT NULL DEFAULT '',
        query          TEXT,
        attempted_at   TEXT    NOT NULL,
        http_status    INTEGER,
        reason         TEXT    NOT NULL,
        attempts       INTEGER NOT NULL DEFAULT 1,
        resolved_at    TEXT,
        request_id     TEXT    NOT NULL DEFAULT '',
        schema_version TEXT    NOT NULL DEFAULT '',
        detail         TEXT
    );
    CREATE INDEX IF NOT EXISTS gaps_open ON gaps (endpoint, resolved_at);
    CREATE INDEX IF NOT EXISTS gaps_request ON gaps (request_id);
    """

    def __init__(self, path: str = ":memory:") -> None:
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.executescript(self._SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row_to_gap(row: sqlite3.Row) -> Gap:
        try:
            reason = GapReason(row["reason"])
        except ValueError:  # an unknown reason is still a fact worth keeping
            reason = GapReason.SERVER_ERROR
        return Gap(
            endpoint=row["endpoint"],
            reason=reason,
            attempted_at=_dt.datetime.fromisoformat(row["attempted_at"]),
            ids=tuple(json.loads(row["ids"])) if row["ids"] else (),
            query=json.loads(row["query"]) if row["query"] else None,
            http_status=row["http_status"],
            attempts=row["attempts"],
            resolved_at=_dt.datetime.fromisoformat(row["resolved_at"]) if row["resolved_at"] else None,
            request_id=row["request_id"],
            schema_version=row["schema_version"],
            detail=row["detail"],
            gap_id=row["gap_id"],
        )

    def record(self, gap: Gap) -> Gap:
        ids_json = json.dumps(list(gap.ids))
        query_json = json.dumps(gap.query, sort_keys=True) if gap.query else None
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM gaps WHERE endpoint=? AND ids=? AND IFNULL(query,'')=IFNULL(?,'')"
                " AND resolved_at IS NULL LIMIT 1",
                (gap.endpoint, ids_json, query_json),
            )
            row = cur.fetchone()
            if row is not None:
                self._conn.execute(
                    "UPDATE gaps SET attempts=attempts+1, attempted_at=?, http_status=?, reason=?,"
                    " request_id=?, detail=? WHERE gap_id=?",
                    (
                        gap.attempted_at.isoformat(),
                        gap.http_status,
                        gap.reason.value,
                        gap.request_id or row["request_id"],
                        gap.detail or row["detail"],
                        row["gap_id"],
                    ),
                )
                self._conn.commit()
                return self._row_to_gap(self._conn.execute(
                    "SELECT * FROM gaps WHERE gap_id=?", (row["gap_id"],)
                ).fetchone())
            cur = self._conn.execute(
                "INSERT INTO gaps (endpoint, ids, query, attempted_at, http_status, reason,"
                " attempts, resolved_at, request_id, schema_version, detail)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    gap.endpoint, ids_json, query_json, gap.attempted_at.isoformat(),
                    gap.http_status, gap.reason.value, gap.attempts,
                    gap.resolved_at.isoformat() if gap.resolved_at else None,
                    gap.request_id, gap.schema_version, gap.detail,
                ),
            )
            self._conn.commit()
            gap.gap_id = cur.lastrowid
            return gap

    def resolve(self, endpoint: str, ids: Iterable[Any], at: _dt.datetime) -> list[Gap]:
        wanted = set(_norm_ids(ids))
        if not wanted:
            return []
        resolved: list[Gap] = []
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM gaps WHERE endpoint=? AND resolved_at IS NULL", (endpoint,)
            ).fetchall()
            for row in rows:
                gap_ids = set(json.loads(row["ids"])) if row["ids"] else set()
                if gap_ids and gap_ids <= wanted:
                    self._conn.execute(
                        "UPDATE gaps SET resolved_at=? WHERE gap_id=?",
                        (at.isoformat(), row["gap_id"]),
                    )
                    gap = self._row_to_gap(row)
                    gap.resolved_at = at
                    resolved.append(gap)
            self._conn.commit()
        return resolved

    def open_gaps(self, endpoint: str | None = None) -> list[Gap]:
        sql = "SELECT * FROM gaps WHERE resolved_at IS NULL"
        args: Sequence[Any] = ()
        if endpoint is not None:
            sql += " AND endpoint=?"
            args = (endpoint,)
        with self._lock:
            return [self._row_to_gap(r) for r in self._conn.execute(sql, args).fetchall()]

    def all_gaps(self, endpoint: str | None = None) -> list[Gap]:
        sql = "SELECT * FROM gaps"
        args: Sequence[Any] = ()
        if endpoint is not None:
            sql += " WHERE endpoint=?"
            args = (endpoint,)
        with self._lock:
            return [self._row_to_gap(r) for r in self._conn.execute(sql, args).fetchall()]


__all__ = ["Gap", "GapReason", "GapStore", "InMemoryGapStore", "SQLiteGapStore"]
