"""One rate-limited, counted, time-limited HTTP client per live backend."""

from __future__ import annotations

from typing import Any

import httpx

from chabagan.adapters.telemetry.live.limiter import QueryCounter, TokenBucket


class BackendError(Exception):
    """The live backend did not answer usefully (down, timeout, HTTP error, bad body)."""


class Backend:
    def __init__(
        self,
        name: str,
        base_url: str,
        limiter: TokenBucket,
        counter: QueryCounter,
        timeout_seconds: float = 5.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.limiter = limiter
        self.counter = counter
        self.client = client or httpx.Client(timeout=timeout_seconds)

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        self.limiter.acquire()
        self.counter.add(self.name)
        try:
            res = self.client.get(f"{self.base_url}{path}", params=params)
            res.raise_for_status()
            return res.json()
        except (httpx.HTTPError, ValueError) as err:
            raise BackendError(f"{self.name}: {type(err).__name__}: {err}") from err
