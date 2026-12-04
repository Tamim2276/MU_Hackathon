"""HTTP side of the §12 errors (plan 6.3): status per code and the exception handlers."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from chabagan.application.ports.events import ConcurrencyConflict, StoreUnavailable
from chabagan.domain.shared.errors import DomainError, ErrorCode, ReadOnlyMode, ValidationFailed

STATUS_FOR_CODE: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_FAILED: 422,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.APPROVAL_MISSING: 409,
    ErrorCode.INVALID_TRANSITION: 409,
    ErrorCode.RECENT_HUMAN_CHANGE: 409,
    ErrorCode.REFUSED_BY_GUARD: 409,
    ErrorCode.VERIFICATION_MISSING: 409,
    ErrorCode.IDEMPOTENCY_KEY_REUSED: 422,
    ErrorCode.READ_ONLY_MODE: 503,
    ErrorCode.AI_UNAVAILABLE: 503,
    ErrorCode.TELEMETRY_UNAVAILABLE: 503,
}


def error_response(err: DomainError) -> JSONResponse:
    return JSONResponse(status_code=STATUS_FOR_CODE[err.code], content=err.body())


async def _domain_error(_: Request, err: Exception) -> JSONResponse:
    assert isinstance(err, DomainError)
    return error_response(err)


async def _validation_error(_: Request, err: Exception) -> JSONResponse:
    assert isinstance(err, RequestValidationError)
    first = err.errors()[0]
    location = [str(part) for part in first.get("loc", ()) if part not in ("body", "query", "path", "header")]
    return error_response(ValidationFailed(".".join(location) or "request", first.get("msg", "invalid")))


async def _store_unavailable(_: Request, err: Exception) -> JSONResponse:
    return error_response(ReadOnlyMode())


async def _conflict(_: Request, err: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={
            "error": ErrorCode.INVALID_TRANSITION.value,
            "message": "The record changed while this request was running.",
            "detail": "Reload it and try again.",
        },
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StoreUnavailable, _store_unavailable)
    app.add_exception_handler(ConcurrencyConflict, _conflict)
