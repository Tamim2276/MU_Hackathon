"""Datasets (contract C2): GET /datasets, POST /datasets/generate and /datasets/upload, DELETE /datasets/{id}.

A dataset is where a run's scenarios come from: `bundled` (./fixtures), `seed-<n>` (generated here with the
organisers' generator) or `upload-<id>` (one fixture file a user uploaded).
"""

from __future__ import annotations

from email.parser import BytesParser
from email.policy import HTTP
from typing import Any

from fastapi import APIRouter, Body, Request, Response, status
from fastapi.responses import JSONResponse

from chabagan.adapters.telemetry.fixture.custom import problems
from chabagan.adapters.telemetry.fixture.datasets import DatasetError
from chabagan.entrypoints.api.schemas.analysis_common import ContainerDep
from chabagan.entrypoints.api.schemas.datasets import CustomIncident

router = APIRouter(tags=["datasets"])

CODES = {404: "NOT_FOUND", 409: "CONFLICT"}
CRLF = "\r\n"


def _error(exc: DatasetError) -> JSONResponse:
    body: dict[str, Any] = {
        "error": CODES.get(exc.status, "VALIDATION_FAILED"),
        "message": exc.message,
        "detail": {},
    }
    if exc.errors is not None:
        body["errors"] = exc.errors
    if exc.output is not None:
        body["output"] = exc.output
    return JSONResponse(status_code=exc.status, content=body)


@router.get("/datasets")
def list_datasets(c: ContainerDep) -> list[dict[str, Any]]:
    return c.get("datasets").list()


@router.post("/datasets/generate", status_code=status.HTTP_201_CREATED, response_model=None)
def generate_dataset(c: ContainerDep, body: dict[str, Any] = Body(...)) -> dict[str, Any] | JSONResponse:  # noqa: B008
    """Organisers' generator with `seed`, then their checker; 400 if the seed is not a whole number."""
    seed = body.get("seed")
    if isinstance(seed, str) and seed.strip().isdigit():
        seed = int(seed.strip())
    try:
        return c.get("datasets").generate(seed)
    except DatasetError as exc:
        return _error(exc)


def _multipart_file(content_type: str, body: bytes) -> tuple[str, bytes] | None:
    """The `file` part of a multipart/form-data body (standard library only; no python-multipart needed)."""
    head = f"Content-Type: {content_type}{CRLF}{CRLF}".encode()
    msg = BytesParser(policy=HTTP).parsebytes(head + body)
    if not msg.is_multipart():
        return None
    for part in msg.iter_parts():
        if part.get_param("name", header="content-disposition") == "file":
            return part.get_filename() or "fixture.json", part.get_payload(decode=True) or b""
    return None


@router.post("/datasets/upload", status_code=status.HTTP_201_CREATED, response_model=None)
async def upload_dataset(request: Request, c: ContainerDep) -> dict[str, Any] | JSONResponse:
    """Multipart field `file` holding one fixture `.json` (a raw JSON body is accepted too)."""
    ctype = request.headers.get("content-type", "")
    body = await request.body()
    if ctype.startswith("multipart/form-data"):
        found = _multipart_file(ctype, body)
        if found is None:
            return _error(DatasetError(422, "no file", [{"field": "file", "problem": "missing"}]))
        name, content = found
    else:
        name, content = "fixture.json", body
    try:
        return c.get("datasets").upload(name, content)
    except DatasetError as exc:
        return _error(exc)


@router.get("/datasets/custom/problems")
def custom_problems() -> list[dict[str, Any]]:
    """The `problem` values the custom-incident form may send (contract C3)."""
    return problems()


@router.post("/datasets/custom", status_code=status.HTTP_201_CREATED, response_model=None)
def custom_incident(req: CustomIncident, c: ContainerDep) -> dict[str, Any] | JSONResponse:
    """Contract C3: a one-scenario dataset built from the form; `problem: other` must end in NEEDS_REVIEW."""
    try:
        return c.get("datasets").custom(req.model_dump())
    except DatasetError as exc:
        return _error(exc)


@router.delete("/datasets/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_dataset(dataset_id: str, c: ContainerDep) -> Response:
    try:
        c.get("datasets").delete(dataset_id)
    except DatasetError as exc:
        return _error(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
