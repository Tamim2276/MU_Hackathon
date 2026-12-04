"""FAULT_AUDIT_STORE_DOWN (test/demo only): the audit trail refuses writes; reads keep working (14C-2).

Wraps any unit-of-work factory. Analysis and history stay readable; anything that must write
an audit record (executing an action, recording an event) fails with StoreUnavailable, which
the API turns into 503 READ_ONLY_MODE.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from chabagan.application.ports.events import StoreUnavailable

REASON = "audit store unreachable (FAULT_AUDIT_STORE_DOWN=1)"


class _AuditStoreDown:
    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def probe(self) -> None:
        raise StoreUnavailable(REASON)

    def append(self, *args: Any, **kwargs: Any) -> int:
        raise StoreUnavailable(REASON)

    def __getattr__(self, name: str) -> Any:  # load and every other read go to the real store
        return getattr(self._inner, name)


class _FaultyUnitOfWork:
    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __enter__(self) -> Any:
        uow = self._inner.__enter__()
        self._real = uow.events
        uow.events = _AuditStoreDown(self._real)
        return uow

    def __exit__(self, *exc: Any) -> Any:
        self._inner.events = self._real  # the inner unit of work commits / rolls back its own store
        return self._inner.__exit__(*exc)


class AuditStoreDownFactory:
    """A unit-of-work factory whose audit trail refuses writes. `inner` is the healthy factory."""

    def __init__(self, inner: Callable[[], Any]) -> None:
        self.inner = inner

    def __call__(self) -> Any:
        return _FaultyUnitOfWork(self.inner())


def audit_store_down(factory: Callable[[], Any]) -> AuditStoreDownFactory:
    return AuditStoreDownFactory(factory)
