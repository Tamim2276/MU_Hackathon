"""Versioned SLO configuration (R1: change the objective in configuration and recompute on the same data).

The file is version 1 (or a new version whenever its content changes); every API change is a new version
with the actor and reason, plus a `config_changed` event. Snapshots record the version they used.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from chabagan.application.ports.analysis import ConfigVersion, ConfigVersionStore, EventPublisher
from chabagan.application.ports.clock import Clock
from chabagan.domain.shared.errors import NotFound, ValidationFailed
from chabagan.domain.shared.events import DomainEvent, EventType
from chabagan.domain.slo.config import SloConfigSet

KIND = "slo"
SERVICE_FIELDS = {
    "objective": "objective",
    "window_days": "window_days",
    "budgeting_method": "budgeting_method",
    "min_events_short": "min_events_short",
    "min_events_long": "min_events_long",
}


class VersionedSloConfig:
    """SloConfigSource backed by config_versions."""

    def __init__(
        self,
        store: ConfigVersionStore,
        parse: Callable[[dict[str, Any]], SloConfigSet],
        load_file: Callable[[], dict[str, Any]],
        clock: Clock,
        events: EventPublisher | None = None,
    ) -> None:
        self.store = store
        self.parse = parse
        self.load_file = load_file
        self.clock = clock
        self.events = events
        self._cache: dict[int, SloConfigSet] = {}

    def sync_from_file(self) -> ConfigVersion:
        """Store the file as a new version when its content differs from the latest stored version."""
        body = self.load_file()
        latest = self.store.latest(KIND)
        if latest is not None and latest.body == body:
            return latest
        self.parse(body)  # never store an invalid file
        vid = self.store.add(KIND, body, "file", "system", "config/slo.yaml loaded", self.clock.now())
        return self.store.get(vid)

    def current(self) -> tuple[int | None, SloConfigSet]:
        latest = self.store.latest(KIND) or self.sync_from_file()
        if latest.id not in self._cache:
            self._cache[latest.id] = self.parse(latest.body)
        return latest.id, self._cache[latest.id]

    def change(
        self, service: str, changes: dict[str, Any], actor: str, role: str, reason: str
    ) -> ConfigVersion:
        """Apply changes for one service → validated new version + config_changed event."""
        if not reason or not reason.strip():
            raise ValidationFailed("reason", "a reason is required for every configuration change")
        latest = self.store.latest(KIND) or self.sync_from_file()
        body = copy.deepcopy(latest.body)
        services = body.get("services", {})
        if service not in services:
            raise NotFound("service", service)
        before = copy.deepcopy(body)
        for key, value in changes.items():
            if value is None:
                continue
            if key in SERVICE_FIELDS:
                services[service][SERVICE_FIELDS[key]] = value
            elif key == "long_window_assumption":
                body["long_window_assumption"] = value
            elif key == "exclusions":  # {rule_id: enabled}
                known = {r["id"]: r for r in body.get("exclusions", [])}
                for rule_id, enabled in value.items():
                    if rule_id not in known:
                        raise NotFound("exclusion rule", rule_id)
                    known[rule_id]["enabled"] = bool(enabled)
            else:
                raise ValidationFailed(key, "this field cannot be changed through the API")
        try:
            self.parse(body)
        except ValueError as exc:
            problems = getattr(exc, "problems", None) or [str(exc)]
            field = str(problems[0]).split(":")[0] if problems else "config"
            raise ValidationFailed(field, "; ".join(str(p) for p in problems)) from exc
        vid = self.store.add(KIND, body, "api", actor, reason.strip(), self.clock.now())
        if self.events is not None:
            self.events.publish(
                DomainEvent(
                    event_type=EventType.CONFIG_CHANGED,
                    at=self.clock.now(),
                    actor=actor,
                    role=role,
                    record_id=f"CFGV-{vid}",
                    note=reason.strip(),
                    before={"version": latest.id, "services": {service: before["services"][service]}},
                    after={
                        "version": vid,
                        "services": {service: body["services"][service]},
                        "long_window_assumption": body.get("long_window_assumption"),
                    },
                    payload={"kind": KIND, "service": service, "changes": changes},
                )
            )
        return self.store.get(vid)
