"""Attribution loop: every incident the detector opened gets one attribution (Y5 S5/S6 pipeline step)."""

from __future__ import annotations

import logging
from typing import Any

from chabagan.domain.shared.errors import DomainError
from chabagan.entrypoints.wiring.analysis import default_container
from chabagan.entrypoints.worker.loop import Loop

log = logging.getLogger(__name__)


def attribute_new(container: Any) -> int:
    """Attribute incidents that have none yet. One failing incident never stops the others."""
    done = 0
    store = container.get("attributions")
    seen: set[str] = set()
    for rec in container.get("detections").list():
        inc = rec.incident_id
        if not inc or inc in seen or store.latest(inc) is not None:
            continue
        seen.add(inc)
        try:
            container.get("attribute_cause").run(inc, rec.run_id, rec.service)
            done += 1
        except DomainError as err:
            log.warning("attribution of %s refused: %s", inc, err)
    return done


def assess_new(container: Any) -> int:
    """Assess impact once for every attributed incident that has no assessment yet (Y6)."""
    done = 0
    impacts = container.get("impacts")
    for body in container.get("attributions").list():
        inc = body.get("incident_id")
        if not inc or impacts.latest(inc) is not None:
            continue
        try:
            container.get("assess_impact").run(inc)
            done += 1
        except DomainError as err:
            log.warning("impact of %s refused: %s", inc, err)
    return done


def _tick(container: Any) -> int:
    return attribute_new(container) + assess_new(container)


LOOP = Loop(name="attribution", every_seconds=2.0, run=lambda: _tick(default_container()))
