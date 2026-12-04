"""Record operator corrections and show where they were reused (R14, Y10 S2; plan 6.1 GET /corrections)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from typing import Any

from chabagan.application.ports.analysis import AttributionStore
from chabagan.application.ports.learn import CorrectionStore
from chabagan.domain.learn.corrections import Correction, validate
from chabagan.domain.shared.errors import NotFound


class Corrections:
    def __init__(
        self, store: CorrectionStore, attributions: AttributionStore, now: Callable[[], datetime]
    ) -> None:
        self.store = store
        self.attributions = attributions
        self.now = now  # wall time: when the operator decided

    def record(
        self,
        *,
        incident_id: str,
        pattern: str,
        intent: str,
        rationale: str,
        actor: str,
        role: str,
        target_kind: str = "intent",
    ) -> Correction:
        validate(pattern, intent, rationale, target_kind)
        latest = self.attributions.latest(incident_id)
        if latest is None:
            raise NotFound("attribution for incident", incident_id)  # a correction corrects a decision
        before = (latest.get("intent") or {}).get("intent")
        draft = Correction(
            id="",
            incident_id=incident_id,
            target_kind=target_kind,
            pattern=pattern,
            intent=intent,
            actor=actor,
            role=role,
            rationale=rationale.strip(),
            created_at=self.now(),
            before=str(before) if before else None,
        )
        cid = self.store.add(draft)
        return next(c for c in self.store.list() if c.id == cid)

    def active(self) -> list[Correction]:
        return [c for c in self.store.list() if c.active]

    def list(self) -> list[dict[str, Any]]:
        """Every correction with the later decisions it changed (attributions citing it in influenced_by)."""
        reused: dict[str, list[dict[str, Any]]] = {}
        for a in self.attributions.list():
            for cid in a.get("influenced_by") or []:
                reused.setdefault(str(cid), []).append(
                    {
                        "attribution_id": a.get("id"),
                        "incident_id": a.get("incident_id"),
                        "intent": (a.get("intent") or {}).get("intent"),
                    }
                )
        return [asdict(c) | {"reused_by": reused.get(c.id, [])} for c in self.store.list()]
