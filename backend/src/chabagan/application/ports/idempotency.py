"""IdempotencyStore port (plan 4.6 and 6.4)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class StoredResponse:
    status_code: int
    body: Mapping[str, Any]
    request_hash: str


class IdempotencyStore(Protocol):
    def get(self, key: str) -> StoredResponse | None: ...
    # Unique and race-safe. Same key + same request: keeps the first response.
    # Same key + different request: raises IdempotencyKeyReused.
    def put(
        self, key: str, scope: str, request_hash: str, response: StoredResponse
    ) -> bool: ...  # True: inserted now
    # Stores the execution result once applied, so a replay returns the final outcome (6.4).
    def update(self, key: str, response: StoredResponse) -> None: ...
