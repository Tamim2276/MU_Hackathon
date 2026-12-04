"""Composition root. Every module in this package that defines register(container, settings) is called."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Callable
from typing import Any


class Container:
    def __init__(self) -> None:
        self._factories: dict[str, Callable[[Container], Any]] = {}
        self._instances: dict[str, Any] = {}
        self._defaults: set[str] = set()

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
        if name not in self._instances:
            self._instances[name] = self._factories[name](self)
        return self._instances[name]


def build(settings: Any) -> Container:
    container = Container()
    for info in pkgutil.iter_modules(__path__):
        module = importlib.import_module(f"{__name__}.{info.name}")
        if hasattr(module, "register"):
            module.register(container, settings)
    return container


_shared: Container | None = None


def shared() -> Container:
    """One container per worker process (loops use this; the API builds its own in create_app)."""
    global _shared
    if _shared is None:
        from chabagan.adapters.config.settings import Settings

        _shared = build(Settings())
    return _shared
