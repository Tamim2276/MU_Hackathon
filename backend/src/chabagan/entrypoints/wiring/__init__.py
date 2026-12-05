"""Composition root. Every module in this package that defines register(container, settings) is called."""

from __future__ import annotations

import importlib
import pkgutil
import threading
from collections.abc import Callable
from typing import Any


class Container:
    def __init__(self) -> None:
        self._factories: dict[str, Callable[[Container], Any]] = {}
        self._instances: dict[str, Any] = {}
        self._defaults: set[str] = set()
        # Worker loops and FastAPI's threadpool resolve names concurrently. One reentrant lock (factories
        # call get() for their own dependencies) makes every name built exactly once and keeps the lazy
        # adapter imports inside factories from running in two threads at the same time.
        self._lock = threading.RLock()

    def provide(self, name: str, factory: Callable[[Container], Any]) -> None:
        """Register a name once; a name registered with provide_default may be replaced once, here."""
        if name in self._factories and name not in self._defaults:
            raise ValueError(f"{name!r} registered twice")
        if name in self._instances:
            raise ValueError(f"{name!r} is already in use; it can no longer be replaced")
        self._defaults.discard(name)
        self._factories[name] = factory

    def provide_default(self, name: str, factory: Callable[[Container], Any]) -> None:
        """Register a name that a later provide() may replace (e.g. an alias a test swaps)."""
        self.provide(name, factory)
        self._defaults.add(name)

    def has(self, name: str) -> bool:
        return name in self._factories

    def get(self, name: str) -> Any:
        try:
            return self._instances[name]  # fast path: already built, no lock
        except KeyError:
            pass
        with self._lock:
            if name not in self._instances:
                self._instances[name] = self._factories[name](self)
            return self._instances[name]


def preload() -> None:
    """Import the SQL table modules once, before any thread starts (worker loops, API request threads,
    the API's metrics flush thread). The models package imports every table module; doing that from
    two threads at once trips Python's import lock ("_DeadlockError ... models.analysis")."""
    importlib.import_module("chabagan.adapters.persistence.sqlalchemy.models")


def build(settings: Any) -> Container:
    container = Container()
    for info in pkgutil.iter_modules(__path__):
        module = importlib.import_module(f"{__name__}.{info.name}")
        if hasattr(module, "register"):
            module.register(container, settings)
    return container


_shared: Container | None = None
_shared_lock = threading.Lock()


def shared() -> Container:
    """One container per worker process (loops use this; the API builds its own in create_app)."""
    global _shared
    if _shared is None:
        with _shared_lock:  # loop threads start together; build it once, not once per thread
            if _shared is None:
                from chabagan.adapters.config.settings import Settings

                _shared = build(Settings())
    return _shared
