"""Live autonomy and kill switch (R15, plan 4.11): read on every decision, so a change takes effect at the
next step. Starts from agent.yaml `autonomy:`; operator changes are stored in the settings store and
recorded as `autonomy_changed` / `kill_switch_toggled` events. The model can never change these."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from chabagan.application.ports.agent import SettingsStore
from chabagan.domain.safety.autonomy import effective_autonomy
from chabagan.domain.safety.levels import AutonomyLevel
from chabagan.domain.shared.errors import ValidationFailed
from chabagan.domain.shared.events import DomainEvent, EventType

SETTINGS_STREAM = "SETTINGS-agent"
LEVELS = ("L0", "L1", "L2", "L3")


def _level(value: str, name: str) -> AutonomyLevel:
    try:
        return AutonomyLevel(str(value).upper())
    except ValueError:
        raise ValidationFailed(name, f"use one of {', '.join(LEVELS)}") from None


class LiveAutonomy:
    def __init__(
        self,
        base: Mapping[str, Any],
        settings: SettingsStore,
        uow_factory: Callable[[], Any] | None = None,
        now: Callable[[], Any] | None = None,
    ) -> None:
        self._base = dict(base or {})
        self._settings = settings
        self._uow = uow_factory
        self._now = now

    # ---------- reads ----------

    def snapshot(self) -> dict[str, Any]:
        stored = self._settings.get("autonomy", None) or {}
        per_action = {**(self._base.get("per_action") or {}), **(stored.get("per_action") or {})}
        return {
            "default": stored.get("default", self._base.get("default", "L1")),
            "per_action": per_action,
            "kill_switch": bool(self._settings.get("kill_switch", self._base.get("kill_switch", False))),
        }

    @property
    def kill_switch(self) -> bool:
        return self.snapshot()["kill_switch"]

    def level(self, action_type: str, incident_override: str | None) -> AutonomyLevel:
        snap = self.snapshot()
        per = snap["per_action"].get(action_type)
        return effective_autonomy(
            per_action=AutonomyLevel(per) if per else None,
            incident_override=AutonomyLevel(incident_override) if incident_override else None,
            global_default=AutonomyLevel(snap["default"]),
            kill_switch=snap["kill_switch"],
        )

    # ---------- operator changes (never the model) ----------

    def change(
        self, *, default: str | None, per_action: Mapping[str, str] | None, actor: str, role: str, reason: str
    ) -> dict[str, Any]:
        if not (reason or "").strip():
            raise ValidationFailed("reason", "say why the autonomy changes")
        before = self.snapshot()
        stored = dict(self._settings.get("autonomy", None) or {})
        if default is not None:
            stored["default"] = _level(default, "default").value
        if per_action:
            merged = dict(stored.get("per_action") or {})
            merged.update({k: _level(v, f"per_action.{k}").value for k, v in per_action.items()})
            stored["per_action"] = merged
        self._settings.set("autonomy", stored, actor)
        after = self.snapshot()
        self._record(EventType.AUTONOMY_CHANGED, actor, role, reason, before, after)
        return after

    def set_kill_switch(self, *, on: bool, actor: str, role: str, reason: str) -> dict[str, Any]:
        if not (reason or "").strip():
            raise ValidationFailed("reason", "say why the kill switch changes")
        before = self.snapshot()
        self._settings.set("kill_switch", bool(on), actor)
        after = self.snapshot()
        self._record(EventType.KILL_SWITCH_TOGGLED, actor, role, reason, before, after)
        return after

    def history(self) -> list[Any]:
        if self._uow is None:
            return []
        with self._uow() as uow:
            return list(uow.events.load(SETTINGS_STREAM))

    def _record(self, kind: EventType, actor: str, role: str, reason: str, before: Any, after: Any) -> None:
        if self._uow is None or self._now is None:
            return
        with self._uow() as uow:
            version = len(uow.events.load(SETTINGS_STREAM))
            event = DomainEvent(event_type=kind, at=self._now(), actor=actor, role=role,
                                record_id=SETTINGS_STREAM, note=reason, before=before, after=after,
                                payload={"reason": reason})  # fmt: skip
            uow.events.append(SETTINGS_STREAM, [event], expected_version=version)
