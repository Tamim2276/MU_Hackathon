"""Learn ports (R14, Y10): where operator corrections are kept."""

from __future__ import annotations

from typing import Protocol

from chabagan.domain.learn.corrections import Correction


class CorrectionStore(Protocol):
    """The `corrections` table: every operator correction, with who, when and why (never deleted)."""

    def add(self, correction: Correction) -> str: ...  # assigns and returns the COR id

    def list(self) -> list[Correction]: ...
