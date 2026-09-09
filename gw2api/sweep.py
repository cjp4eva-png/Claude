"""Sweeps: collect a snapshot, survive an interruption, say you are alive.

A sweep is the repeating job the hub actually runs. Three properties matter
more than speed:

* **Resumable.** Progress is saved after every chunk, so a sweep stopped at
  request 90 of 135 continues at 91 rather than starting over.
* **Honest about holes.** Whatever the sweep could not fetch is recorded as a
  gap and counted in the report, so "we collected 26,800 of 27,000 prices" is
  visible rather than implied.
* **Visibly alive.** Every cycle writes a health file and logs a heartbeat, so
  "is it working?" is answerable without reading code.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from .client import GW2Client, chunked
from .clock import Clock, SystemClock
from .errors import GW2Error
from .observability import fields, get_logger
from .provenance import new_request_id
from .ratelimit import Priority
from .settings import Settings
from .storage import (
    ObservationWriter,
    StateStore,
    SweepState,
    ensure_directories,
    fingerprint,
    write_health,
)


@dataclass
class SweepReport:
    """What one sweep did, in the terms an operator asks about."""

    endpoint: str
    run_id: str
    resumed: bool = False
    total_ids: int = 0
    chunks_total: int = 0
    chunks_done: int = 0
    records: int = 0
    missing: int = 0
    requests: int = 0
    seconds: float = 0.0
    interrupted: bool = False
    output_file: str | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.interrupted and self.chunks_done == self.chunks_total

    def summary(self) -> str:
        return fields(
            endpoint=self.endpoint,
            items=self.total_ids,
            collected=self.records,
            missing=self.missing or None,
            requests=self.requests,
            seconds=round(self.seconds, 1),
            resumed="yes" if self.resumed else None,
            interrupted="yes" if self.interrupted else None,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "endpoint": self.endpoint,
            "run_id": self.run_id,
            "resumed": self.resumed,
            "items_requested": self.total_ids,
            "records_collected": self.records,
            "missing": self.missing,
            "requests_spent": self.requests,
            "seconds": round(self.seconds, 2),
            "complete": self.complete,
            "interrupted": self.interrupted,
            "output_file": self.output_file,
            "errors": list(self.errors),
        }


class SweepRunner:
    """Runs sweeps once or on a schedule."""

    def __init__(
        self,
        client: GW2Client,
        settings: Settings,
        *,
        clock: Clock | None = None,
        logger: Any = None,
        state_store: StateStore | None = None,
        writer_factory: Callable[[str, str], ObservationWriter] | None = None,
    ) -> None:
        self.client = client
        self.settings = settings
        self.clock = clock or client.clock or SystemClock()
        self.log = logger or get_logger("sweep")
        self.state = state_store or StateStore(settings.storage.state_directory)
        self._writer_factory = writer_factory or (
            lambda endpoint, run_id: ObservationWriter(
                settings.storage.directory, endpoint, run_id, clock=self.clock
            )
        )
        self.last_reports: dict[str, SweepReport] = {}
        self.cycles = 0

    # ---------------------------------------------------------------- ids

    def ids_for(self, endpoint: str) -> list[Any]:
        """The watchlist if configured, otherwise everything the endpoint lists.

        Sorted, because chunk boundaries have to be reproducible for a resume
        to line up with what was already collected.
        """
        if self.settings.sweep.watchlist:
            return sorted(self.settings.sweep.watchlist)
        return sorted(self.client.get_index(endpoint, priority=Priority.MARKET_SWEEP))

    # -------------------------------------------------------------- single

    def run_once(self, endpoint: str, *, stop: threading.Event | None = None) -> SweepReport:
        """Collect one snapshot of ``endpoint``, resuming if one was interrupted."""
        started = self.clock.monotonic()
        ids = self.ids_for(endpoint)
        size = self.settings.sweep.ids_per_request
        chunks = list(chunked(ids, size))
        print_id = fingerprint(ids, size)

        state = self.state.load(endpoint) if self.settings.sweep.resume_interrupted else None
        resumed = bool(
            state
            and not state.complete
            and state.fingerprint == print_id
            and state.completed_chunks
        )
        if not resumed:
            state = SweepState(
                endpoint=endpoint,
                run_id=new_request_id(),
                started_at=self.clock.now().isoformat(),
                fingerprint=print_id,
                chunk_size=size,
                total_chunks=len(chunks),
                total_ids=len(ids),
            )
        assert state is not None

        writer = self._writer_factory(endpoint, state.run_id)
        state.output_file = str(writer.path)
        report = SweepReport(
            endpoint=endpoint, run_id=state.run_id, resumed=resumed,
            total_ids=len(ids), chunks_total=len(chunks),
            chunks_done=len(state.completed_chunks), records=state.records_written,
            missing=state.missing_ids, requests=state.requests_spent,
            output_file=str(writer.path),
        )

        self.log.info(
            "sweep start %s",
            fields(endpoint=endpoint, items=len(ids), requests_needed=len(chunks) - report.chunks_done,
                   resumed="yes" if resumed else None, run=state.run_id[:8]),
        )

        done = set(state.completed_chunks)
        try:
            for index, chunk in enumerate(chunks):
                if index in done:
                    continue
                if stop is not None and stop.is_set():
                    report.interrupted = True
                    break
                result = self.client.get_ids(
                    endpoint, chunk, priority=Priority.MARKET_SWEEP, request_id=state.run_id
                )
                writer.write(result.rows())

                state.completed_chunks.append(index)
                state.records_written += len(result.records)
                state.missing_ids += len(result.missing_ids)
                state.requests_spent += result.requests_made
                self.state.save(state)   # after every chunk: this is the resume point

                report.chunks_done = len(state.completed_chunks)
                report.records = state.records_written
                report.missing = state.missing_ids
                report.requests = state.requests_spent
                report.errors.extend(str(e) for e in result.errors)
        except KeyboardInterrupt:
            report.interrupted = True
            self.log.warning(
                "sweep interrupted %s",
                fields(endpoint=endpoint, done=f"{report.chunks_done}/{report.chunks_total}",
                       note="progress saved; the next run continues from here"),
            )
            raise
        except GW2Error as exc:
            report.interrupted = True
            report.errors.append(str(exc))
            self.log.error("sweep stopped endpoint=%s error=%s", endpoint, exc)

        report.seconds = self.clock.monotonic() - started
        if report.complete:
            state.finished_at = self.clock.now().isoformat()
            self.state.save(state)
            self.log.info("sweep done %s", report.summary())
        else:
            self.log.warning("sweep incomplete %s", report.summary())

        self.last_reports[endpoint] = report
        return report

    # --------------------------------------------------------------- cycle

    def run_cycle(self, *, stop: threading.Event | None = None) -> list[SweepReport]:
        """One pass over every configured endpoint, then a health update."""
        reports = []
        for endpoint in self.settings.sweep.endpoints:
            if stop is not None and stop.is_set():
                break
            reports.append(self.run_once(endpoint, stop=stop))
        self.cycles += 1
        self.write_health(reports)
        return reports

    def run_forever(self, *, stop: threading.Event | None = None, max_cycles: int | None = None) -> int:
        """Sweep on the configured interval until asked to stop."""
        stop = stop or threading.Event()
        interval = self.settings.sweep.interval_seconds
        self.log.info(
            "starting %s",
            fields(every=f"{self.settings.sweep.interval_minutes:g}min",
                   endpoints=",".join(self.settings.sweep.endpoints)),
        )
        while not stop.is_set():
            self.run_cycle(stop=stop)
            if max_cycles is not None and self.cycles >= max_cycles:
                break
            self.log.info("heartbeat %s", self.heartbeat())
            if self.clock.wait(interval, stop):
                break
        self.log.info("stopped after %d cycle(s)", self.cycles)
        return self.cycles

    # -------------------------------------------------------------- health

    def heartbeat(self) -> str:
        limiter = self.client.limiter.snapshot()
        return fields(
            alive="yes",
            cycles=self.cycles,
            requests=self.client.requests_made,
            budget=f"{limiter['level']:.0f}/{limiter['capacity']:.0f}",
            open_gaps=len(self.client.gaps.open_gaps()),
            key=self.client.key_health.state.value if self.client.has_key else "none",
            next_sweep=f"{self.settings.sweep.interval_minutes:g}min",
        )

    def health_payload(self, reports: Sequence[SweepReport] = ()) -> dict[str, Any]:
        return {
            "alive": True,
            "checked_at": self.clock.now().isoformat(),
            "cycles_completed": self.cycles,
            "requests_made": self.client.requests_made,
            "open_gaps": len(self.client.gaps.open_gaps()),
            "api_key": self.client.key_health.state.value if self.client.has_key else "not set",
            "schema_version": self.client.config.schema_version,
            "game_build": self.client.cache.game_build,
            "rate_limit": self.client.limiter.snapshot(),
            "last_sweeps": {r.endpoint: r.to_dict() for r in reports} or
                           {e: r.to_dict() for e, r in self.last_reports.items()},
        }

    def write_health(self, reports: Sequence[SweepReport] = ()) -> None:
        write_health(self.settings, self.health_payload(reports))


def build_runner(
    settings: Settings,
    *,
    client: GW2Client | None = None,
    clock: Clock | None = None,
    logger: Any = None,
) -> tuple[GW2Client, SweepRunner]:
    """Wire a client and a runner from validated settings."""
    ensure_directories(settings)
    client = client or GW2Client.from_settings(settings, clock=clock, logger=logger)
    return client, SweepRunner(client, settings, clock=clock, logger=logger)


__all__ = ["SweepRunner", "SweepReport", "build_runner"]
