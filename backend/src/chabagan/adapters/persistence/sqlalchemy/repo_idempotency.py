"""PostgreSQL IdempotencyStore (table idempotency_keys, plan 5.5 and 6.4)."""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from chabagan.adapters.persistence.sqlalchemy.models.incidents import IdempotencyKeyRow
from chabagan.adapters.persistence.sqlalchemy.repo_events import _jsonable
from chabagan.application.ports.idempotency import StoredResponse
from chabagan.domain.shared.errors import IdempotencyKeyReused


class SqlIdempotencyStore:
    def __init__(self, session: Session) -> None:
        self._s = session

    def get(self, key: str) -> StoredResponse | None:
        row = self._s.get(IdempotencyKeyRow, key, populate_existing=True)
        if row is None:
            return None
        return StoredResponse(
            status_code=row.response_status, body=row.response_body, request_hash=row.request_hash
        )

    def put(self, key: str, scope: str, request_hash: str, response: StoredResponse) -> bool:
        inserted = self._s.execute(
            insert(IdempotencyKeyRow)
            .values(
                key=key,
                scope=scope,
                request_hash=request_hash,
                response_status=response.status_code,
                response_body=_jsonable(dict(response.body)),
            )
            .on_conflict_do_nothing(index_elements=["key"])
            .returning(IdempotencyKeyRow.key)
        ).first()
        row = self._s.get(IdempotencyKeyRow, key, populate_existing=True)
        if row is None or row.request_hash != request_hash or row.scope != scope:
            raise IdempotencyKeyReused(key)
        return inserted is not None

    def update(self, key: str, response: StoredResponse) -> None:
        row = self._s.get(IdempotencyKeyRow, key, populate_existing=True)
        if row is None or row.request_hash != response.request_hash:
            raise IdempotencyKeyReused(key)
        row.response_status = response.status_code
        row.response_body = _jsonable(dict(response.body))
        self._s.flush()
