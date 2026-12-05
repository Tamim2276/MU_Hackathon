"""FastAPI app factory.

Routers are auto-discovered: every module in entrypoints/api/routers that defines `router`
is included. Team members add router files; they never edit this file.
Every response carries X-Request-Id, X-Instance-Id and X-App-Version (plan section 6).
"""

from __future__ import annotations

import importlib
import pkgutil
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from chabagan.adapters.config.settings import Settings
from chabagan.entrypoints import wiring
from chabagan.entrypoints.api import routers as routers_pkg
from chabagan.entrypoints.api.errors import install_error_handlers


def create_app(container: wiring.Container | None = None, settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    wiring.preload()  # before request threads and the metrics flush thread start (import deadlock)
    app = FastAPI(title="CHA-BAGAN OPS AI", version=settings.app_version)
    app.state.container = container or wiring.build(settings)
    install_error_handlers(app)

    @app.middleware("http")
    async def identity_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Instance-Id"] = settings.instance_id
        response.headers["X-App-Version"] = settings.app_version
        return response

    for info in pkgutil.iter_modules(routers_pkg.__path__):
        module = importlib.import_module(f"{routers_pkg.__name__}.{info.name}")
        router = getattr(module, "router", None)
        if router is not None:
            app.include_router(router)
        install = getattr(module, "install", None)
        if callable(install):  # a router module may also add middleware (A8 self-telemetry)
            install(app)
    return app
