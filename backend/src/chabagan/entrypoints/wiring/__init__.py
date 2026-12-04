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

    def provide(self, name: str, factory: Callable[[Container], Any]) -> None:
        if name in self._factories:
            raise ValueError(f"{name!r} registered twice")
        self._factories[name] = factory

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
