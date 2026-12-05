"""Input guardrail loop [Ragib] (R16, scenario Q): scans each incident's run for injection attempts once and
records `injection_flagged` in the incident history. The flagged text stays evidence and is never obeyed."""

from __future__ import annotations

import logging

from chabagan.domain.shared.errors import NotFound
from chabagan.entrypoints import wiring
from chabagan.entrypoints.worker.loop import Loop

log = logging.getLogger("worker.guardrails")
_done: set[str] = set()


def scan_new_incidents(container: object) -> int:
    svc = container.get("guardrail_service")  # type: ignore[attr-defined]
    flagged = 0
    for row in container.get("incident_service").list():  # type: ignore[attr-defined]
        if row["id"] in _done:
            continue
        try:
            flagged += svc.flag_incident(row["id"])
            _done.add(row["id"])
        except NotFound as err:  # the incident's run is gone: nothing to scan, and retrying cannot help
            log.warning("guardrail scan skipped for %s: %s", row["id"], err)
            _done.add(row["id"])
        except Exception:  # one bad run must not stop the others; retried next tick
            log.exception("guardrail scan failed for %s", row["id"])
    return flagged


LOOP = Loop(name="guardrails", every_seconds=3, run=lambda: scan_new_incidents(wiring.shared()))
