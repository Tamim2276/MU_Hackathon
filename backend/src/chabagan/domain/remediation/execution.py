"""An execution: one requested side effect, bound to one idempotency key (plan 5.4 executions)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Execution:
    id: str
    context_kind: str  # incident | release
    context_id: str
    action_id: str
    idempotency_key: str
    request_hash: str
    actor: str
    status: str  # queued | applied | failed | compensated | refused | reverted
    adapter: str
    queued_at: datetime
    before_value: str | None = None
    after_value: str | None = None
    handle: str | None = None
    error: str | None = None
    applied_at: datetime | None = None
