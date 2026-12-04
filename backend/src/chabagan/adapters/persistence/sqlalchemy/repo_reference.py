"""Seed of Ragib's reference tables (plan 5.9): demo users for each role, kill switch off."""

from __future__ import annotations

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from chabagan.adapters.persistence.sqlalchemy.models.incidents import DemoUserRow, SystemSettingRow

DEMO_USERS = (
    ("demo-sre", "SRE on call (demo)", "sre_oncall", "sre"),
    ("demo-platform", "Platform engineer (demo)", "platform_engineer", "platform"),
    ("demo-owner", "Service owner (demo)", "service_owner", "payments"),
    ("demo-manager", "Engineering manager (demo)", "eng_manager", "payments"),
    ("agent", "Agent", "agent", "platform"),
)

DEFAULT_SETTINGS = {"kill_switch": False}


def seed_reference_data(session: Session) -> None:
    """Idempotent: existing rows are left as they are."""
    session.execute(
        insert(DemoUserRow)
        .values([{"id": i, "display_name": n, "role": r, "team": t} for i, n, r, t in DEMO_USERS])
        .on_conflict_do_nothing(index_elements=["id"])
    )
    session.execute(
        insert(SystemSettingRow)
        .values([{"key": k, "value": v, "updated_by": "seed"} for k, v in DEFAULT_SETTINGS.items()])
        .on_conflict_do_nothing(index_elements=["key"])
    )
    session.flush()
