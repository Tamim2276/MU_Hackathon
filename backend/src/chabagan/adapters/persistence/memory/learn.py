"""In-memory corrections store (R14, Y10)."""

from __future__ import annotations

import threading
from dataclasses import replace

from chabagan.domain.learn.corrections import Correction


class InMemoryCorrections:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rows: list[Correction] = []

    def add(self, correction: Correction) -> str:
        with self._lock:
            cid = f"COR-{len(self._rows) + 1:04d}"
            self._rows.append(replace(correction, id=cid))
            return cid

    def list(self) -> list[Correction]:
        with self._lock:
            return list(self._rows)
