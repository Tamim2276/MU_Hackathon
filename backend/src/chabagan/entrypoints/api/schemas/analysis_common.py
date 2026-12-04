"""Helpers shared by Yeaser's routers: §12 error bodies and JSON-ready conversion of domain objects.

`fail()` raises an HTTPException whose body is exactly `{"error", "message", "detail"}` (plan 6.3),
so the shape is right before and after Ragib's global DomainError handler (entrypoints/api/errors.py) lands.
"""

from __future__ import annotations

from typing import Annotated, Any, NoReturn

from fastapi import Depends, HTTPException

from chabagan.domain.shared.errors import DomainError, ErrorCode
from chabagan.domain.shared.serial import jsonable
from chabagan.entrypoints.wiring.analysis import container_dep

ContainerDep = Annotated[Any, Depends(container_dep)]

__all__ = ["ContainerDep", "fail", "jsonable"]

STATUS = {
    ErrorCode.VALIDATION_FAILED: 422,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.TELEMETRY_UNAVAILABLE: 503,
    ErrorCode.READ_ONLY_MODE: 503,
}


def fail(err: DomainError) -> NoReturn:
    raise HTTPException(status_code=STATUS.get(err.code, 409), detail=err.body())
