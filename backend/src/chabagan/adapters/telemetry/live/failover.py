"""Live ↔ backup telemetry with automatic failover (14C-1, backend level).

The live path (Prometheus / Loki / Tempo) is preferred. When a live call fails — or the circuit breaker
is open after repeated failures — the same question goes to the fixture store, the answer says so in
its gaps, and a `telemetry_failover` is reported once per switch (and again when live comes back).
If both paths fail the analysis stops with TelemetryUnavailable: never a made-up "no errors".

Everything that is not a read query (writes, the run repository, ...) is passed to the fixture store.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from chabagan.application.ports.telemetry import QueryResult
from chabagan.domain.shared.errors import TelemetryUnavailable

log = logging.getLogger("telemetry")

LIVE, BACKUP = "live", "fixture-db"


class CircuitBreaker:
    """Opens after `failures_to_open` failures in a row; after `open_seconds` one call may probe live."""

    def __init__(
        self, failures_to_open: int = 3, open_seconds: float = 30.0, now: Callable[[], float] = time.monotonic
    ) -> None:
        self.failures_to_open = failures_to_open
        self.open_seconds = open_seconds
        self._now = now
        self.failures = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "half_open" if self._now() - self.opened_at >= self.open_seconds else "open"

    def allow(self) -> bool:
        return self.state != "open"

    def success(self) -> None:
        self.failures = 0
        self.opened_at = None

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.failures_to_open or self.state == "half_open":
            self.opened_at = self._now()


class FailoverTelemetry:
    """MetricsQuery + LogQuery + TraceQuery over live backends, the fixture store as automatic backup."""

    def __init__(
        self,
        backup: Any,
        metrics: Any | None = None,
        logs: Any | None = None,
        traces: Any | None = None,
        breaker: CircuitBreaker | None = None,
        on_switch: Callable[[str, str, str], None] | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.backup = backup
        self.live = {"metrics": metrics, "logs": logs, "traces": traces}
        self.breaker = breaker or CircuitBreaker()
        self.on_switch = on_switch
        self._now = now or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self.path_in_use = LIVE
        self.last_failover_at: datetime | None = None
        self.last_error: str | None = None

    # ---------- the read ports ----------
    def requests(self, run_id: str, start: datetime, end: datetime) -> QueryResult[Any]:
        return self._ask("metrics", "requests", (run_id, start, end), {})

    def window_metrics(
        self, run_id: str, name: str | None = None, labels: dict[str, str] | None = None
    ) -> QueryResult[Any]:
        return self._ask("metrics", "window_metrics", (run_id, name, labels), {})

    def counters(
        self,
        run_id: str,
        name: str,
        labels: dict[str, str] | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> QueryResult[Any]:
        return self._ask("metrics", "counters", (run_id, name, labels, start, end), {})

    def logs(self, run_id: str, start: datetime, end: datetime, **kw: Any) -> QueryResult[Any]:
        return self._ask("logs", "logs", (run_id, start, end), kw)

    def spans(self, run_id: str, start: datetime, end: datetime, **kw: Any) -> QueryResult[Any]:
        return self._ask("traces", "spans", (run_id, start, end), kw)

    def __getattr__(self, name: str) -> Any:  # writes, runs, changes: the fixture store owns them
        return getattr(self.backup, name)

    # ---------- failover ----------
    def status(self) -> dict[str, Any]:
        return {
            "path_in_use": self.path_in_use,
            "breaker": self.breaker.state,
            "last_failover_at": None
            if self.last_failover_at is None
            else self.last_failover_at.isoformat().replace("+00:00", "Z"),
            "last_error": self.last_error,
        }

    def _ask(self, kind: str, method: str, args: tuple[Any, ...], kw: dict[str, Any]) -> QueryResult[Any]:
        live = self.live.get(kind)
        live_error: str | None = None
        if live is not None and self.breaker.allow():
            try:
                result = getattr(live, method)(*args, **kw)
            except Exception as err:  # any live failure: the backup answers
                live_error = f"{type(err).__name__}: {err}"
                self.breaker.failure()
            else:
                if not (result.degraded and not result.items):
                    self.breaker.success()
                    self._switch(LIVE, f"{kind} answered by {result.backend}")
                    return result
                # The live backend answered but cannot serve this question (e.g. request rows are not in
                # Prometheus): ask the fixture store, without counting it as a failure or a failover.
                return self._from_backup(method, args, kw, "; ".join(result.gaps) or "not on the live path")
        elif live is None:
            live_error = f"no live {kind} backend configured"
        else:
            live_error = f"live {kind} breaker open"
        if live is not None and "breaker open" not in live_error:
            self._switch(BACKUP, live_error)
        return self._from_backup(method, args, kw, live_error)

    def _from_backup(
        self, method: str, args: tuple[Any, ...], kw: dict[str, Any], why: str
    ) -> QueryResult[Any]:
        live_error = why
        try:
            backup = getattr(self.backup, method)(*args, **kw)
        except Exception as err:
            log.error("telemetry unavailable on both paths: live %s; backup %s", live_error, err)
            raise TelemetryUnavailable() from err
        note = f"live path not used ({live_error}); answered by {BACKUP}"
        return replace(backup, gaps=[*backup.gaps, note], degraded=True)

    def _switch(self, to: str, reason: str) -> None:
        with self._lock:
            if self.path_in_use == to:
                return
            frm, self.path_in_use = self.path_in_use, to
            self.last_failover_at = self._now()
            self.last_error = None if to == LIVE else reason
        log.warning("telemetry failover %s -> %s: %s", frm, to, reason)
        if self.on_switch is not None:
            try:
                self.on_switch(frm, to, reason)
            except Exception:  # reporting must never break analysis
                log.exception("telemetry_failover event could not be recorded")
