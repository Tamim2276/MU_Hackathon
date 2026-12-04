"""Simulated world tables (plan 5.7)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from chabagan.adapters.persistence.sqlalchemy.base import Base

TZ = DateTime(timezone=True)


class WorldObjectRow(Base):
    __tablename__ = "world_objects"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    target: Mapped[str] = mapped_column(String(256), primary_key=True)
    field: Mapped[str] = mapped_column(String(256), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[str] = mapped_column(String(64), default="seed")
    updated_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class WorldAppliedKeyRow(Base):
    __tablename__ = "world_applied_keys"

    idempotency_key: Mapped[str] = mapped_column(String(256), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(256))
    field: Mapped[str] = mapped_column(String(256))
    before: Mapped[str | None] = mapped_column(Text)
    after: Mapped[str] = mapped_column(Text)
    applied_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())
