"""FastAPI app factory.

Routers are auto-discovered: every module in entrypoints/api/routers that defines `router`
is included. Team members add router files; they never edit this file.
"""

from __future__ import annotations

import importlib
import pkgutil

from fastapi import FastAPI

from chabagan.entrypoints.api import routers as routers_pkg


def create_app() -> FastAPI:
    app = FastAPI(title="CHA-BAGAN OPS AI", version="1.0.0")
    for info in pkgutil.iter_modules(routers_pkg.__path__):
        module = importlib.import_module(f"{routers_pkg.__name__}.{info.name}")
        router = getattr(module, "router", None)
        if router is not None:
            app.include_router(router)
    return app
