"""In-memory IdempotencyStore."""

from __future__ import annotations

import threading

from chabagan.application.ports.idempotency import StoredResponse
from chabagan.domain.shared.errors import IdempotencyKeyReused


class InMemoryIdempotencyStore:
    def __init__(self) -> None:
        self._items: dict[str, tuple[str, StoredResponse]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> StoredResponse | None:
        item = self._items.get(key)
        return item[1] if item else None

    def put(self, key: str, scope: str, request_hash: str, response: StoredResponse) -> bool:
        with self._lock:
            existing = self._items.get(key)
            if existing is None:
                self._items[key] = (scope, response)
                return True
            if existing[1].request_hash != request_hash or existing[0] != scope:
                raise IdempotencyKeyReused(key)
            return False

    def update(self, key: str, response: StoredResponse) -> None:
        with self._lock:
            scope, existing = self._items[key]
            if existing.request_hash != response.request_hash:
                raise IdempotencyKeyReused(key)
            self._items[key] = (scope, response)
