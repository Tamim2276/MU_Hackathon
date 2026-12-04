"""Simulated cluster: direct (out-of-band) edits of the simulated world, idempotent per key (plan 4.12)."""

from __future__ import annotations

from typing import Protocol

from chabagan.application.ports.remediation import RemediationCommand, RemediationResult


class AppliedWorld(Protocol):
    def read(self, run_id: str, target: str, field: str) -> str | None: ...
    def write(self, run_id: str, target: str, field: str, value: str) -> None: ...
    def applied(self, key: str) -> tuple[str | None, str] | None: ...
    def record_applied(
        self, key: str, run_id: str, target: str, field: str, before: str | None, after: str
    ) -> bool: ...


class SimulatedCluster:
    name = "simulated_cluster"
    out_of_band = True

    def __init__(self, world: AppliedWorld) -> None:
        self._world = world

    def read_live(self, run_id: str, target: str, field: str) -> str | None:
        return self._world.read(run_id, target, field)

    def dry_run(self, cmd: RemediationCommand) -> RemediationResult:
        before = self.read_live(cmd.run_id, cmd.target, cmd.field)
        return RemediationResult(ok=True, before=before, after=cmd.to_value)

    def apply(self, cmd: RemediationCommand) -> RemediationResult:
        done = self._world.applied(cmd.idempotency_key)
        if done is not None:  # applied before (e.g. the worker crashed before "done"): no second effect
            return RemediationResult(ok=True, before=done[0], after=done[1], replayed=True)
        before = self.read_live(cmd.run_id, cmd.target, cmd.field)
        if not self._world.record_applied(
            cmd.idempotency_key, cmd.run_id, cmd.target, cmd.field, before, cmd.to_value
        ):
            done = self._world.applied(cmd.idempotency_key)  # a parallel worker won
            return RemediationResult(
                ok=True, before=done[0] if done else before, after=cmd.to_value, replayed=True
            )
        self._world.write(cmd.run_id, cmd.target, cmd.field, cmd.to_value)
        return RemediationResult(ok=True, before=before, after=cmd.to_value)

    def compensate(self, cmd: RemediationCommand) -> RemediationResult:
        done = self._world.applied(cmd.idempotency_key)
        if done is None:
            return RemediationResult(ok=True, before=None, after=None)  # nothing was applied
        before, after = done
        if before is not None:
            self._world.write(cmd.run_id, cmd.target, cmd.field, before)
        return RemediationResult(ok=True, before=after, after=before)
