"""History entries in the 6.5 shape: `before` / `after` are small objects such as {"status": ...}."""

from __future__ import annotations

from typing import Any

from chabagan.domain.lifecycle.incident import STATUS_EVENTS
from chabagan.domain.shared.events import EventType, RecordedEvent
from chabagan.entrypoints.api.schemas.incidents import iso_z

_VALUE_KEY: dict[EventType, str] = {
    EventType.SEVERITY_CHANGED: "severity",
    EventType.IMPACT_ASSESSED: "severity",
    EventType.ATTRIBUTION_CORRECTED: "attribution_id",
}


def _wrap(event: RecordedEvent, value: Any) -> Any:
    if value is None or isinstance(value, dict):
        return value
    if event.event_type in STATUS_EVENTS:
        return {"status": value}
    return {_VALUE_KEY.get(event.event_type, "value"): value}


def history_entry(event: RecordedEvent) -> dict[str, Any]:
    after = _wrap(event, event.after)
    if after is None and event.payload:
        after = dict(event.payload)
    return {
        "id": int(event.id.rsplit("-", 1)[-1]),
        "stream_id": event.stream_id,
        "seq": event.seq,
        "event_type": event.event_type.value,
        "at": iso_z(event.at),
        "actor": event.actor,
        "role": event.role,
        "record_id": event.record_id,
        "note": event.note,
        "before": _wrap(event, event.before),
        "after": after,
        "payload": dict(event.payload),
    }
