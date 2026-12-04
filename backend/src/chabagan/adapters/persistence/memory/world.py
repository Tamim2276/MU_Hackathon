"""In-memory WorldState (Yeaser's replay seeds it until the PostgreSQL version exists in R4)."""

from __future__ import annotations

import threading


class InMemoryWorldState:
    def __init__(self) -> None:
        self._runs: dict[str, dict[str, dict[str, str]]] = {}
        self._applied: dict[str, tuple[str | None, str]] = {}
        self.writes = 0  # for tests: how many real changes happened
        self._lock = threading.Lock()

    def seed(self, run_id: str, objects: list[tuple[str, str, str]]) -> None:
        with self._lock:
            run = self._runs.setdefault(run_id, {})
            for target, field, value in objects:
                run.setdefault(target, {})[field] = value

    def read(self, run_id: str, target: str, field: str) -> str | None:
        return self._runs.get(run_id, {}).get(target, {}).get(field)

    def snapshot(self, run_id: str) -> dict[str, dict[str, str]]:
        return {target: dict(fields) for target, fields in self._runs.get(run_id, {}).items()}

    def write(self, run_id: str, target: str, field: str, value: str) -> None:
        with self._lock:
            self._runs.setdefault(run_id, {}).setdefault(target, {})[field] = value
            self.writes += 1

    def applied(self, key: str) -> tuple[str | None, str] | None:
        return self._applied.get(key)

    def record_applied(
        self, key: str, run_id: str, target: str, field: str, before: str | None, after: str
    ) -> bool:
        with self._lock:
            if key in self._applied:
                return False
            self._applied[key] = (before, after)
            return True
