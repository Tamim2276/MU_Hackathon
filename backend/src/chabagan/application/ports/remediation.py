"""Remediation port (plan 4.6): simulated cluster (out of band) or Git pull request (desired state)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class RemediationCommand:
    run_id: str
    action_id: str
    idempotency_key: str  # one key per field change; apply() is idempotent on it
    type: str
    target: str  # "Kind/name"
    field: str
    from_value: str | None
    to_value: str
    dry_run: bool = False


@dataclass(frozen=True)
class RemediationResult:
    ok: bool
    before: str | None
    after: str | None
    handle: str | None = None  # PR id, sync id, ...
    error: str | None = None
    replayed: bool = False  # True: this key was applied before; nothing changed now
    pending: str | None = None  # Git PR path: merged, waiting for the controller to sync (why / until when)


class Remediation(Protocol):
    name: str  # "simulated_cluster" | "git_pr"
    out_of_band: bool

    def read_live(self, run_id: str, target: str, field: str) -> str | None: ...
    def dry_run(self, cmd: RemediationCommand) -> RemediationResult: ...
    def apply(self, cmd: RemediationCommand) -> RemediationResult: ...
    def compensate(self, cmd: RemediationCommand) -> RemediationResult: ...
