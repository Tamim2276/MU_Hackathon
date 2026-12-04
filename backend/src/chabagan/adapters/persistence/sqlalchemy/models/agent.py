"""Agent and guardrail tables [Ragib] (plan 5.6). Trajectory tables arrive with R7."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from chabagan.adapters.persistence.sqlalchemy.base import Base

TZ = DateTime(timezone=True)
JSONType = JSON().with_variant(JSONB(), "postgresql")


class GuardrailViolationRow(Base):
    __tablename__ = "guardrail_violations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    agent_run_id: Mapped[str | None] = mapped_column(String(64), index=True)
    incident_id: Mapped[str | None] = mapped_column(String(64), index=True)
    layer: Mapped[str] = mapped_column(String(16))
    guard: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text)
    raw_excerpt: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class InjectionFlagRow(Base):
    __tablename__ = "injection_flags"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    incident_id: Mapped[str | None] = mapped_column(String(64), index=True)
    source_kind: Mapped[str] = mapped_column(String(16))
    source_ref: Mapped[str] = mapped_column(String(128))
    excerpt: Mapped[str] = mapped_column(Text)
    patterns: Mapped[Any] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class GuardrailScanRow(Base):
    """Runs whose untrusted text was already scanned (so the loop scans each run once)."""

    __tablename__ = "guardrail_scans"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scanned_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class AgentRunRow(Base):
    """One agent run (AGR-0001): status, budgets used, stop reason. Details kept in `body`."""

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    incident_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32))
    body: Mapped[Any] = mapped_column(JSONType)
    started_at: Mapped[datetime] = mapped_column(TZ, server_default=func.now())


class AgentStepRow(Base):
    """One trajectory step: agent, node, tool, arguments, result, guardrail decisions, tokens, duration."""

    __tablename__ = "agent_steps"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    agent_run_id: Mapped[str] = mapped_column(String(32), index=True)
    step_no: Mapped[int] = mapped_column(BigInteger)
    body: Mapped[Any] = mapped_column(JSONType)


class AgentRouteDecisionRow(Base):
    """One supervisor decision: situation, AI suggestion, chosen move, allowed or refused, reason."""

    __tablename__ = "agent_route_decisions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    agent_run_id: Mapped[str] = mapped_column(String(32), index=True)
    step_no: Mapped[int] = mapped_column(BigInteger)
    body: Mapped[Any] = mapped_column(JSONType)


class AgentOwnerRow(Base):
    """A human took over this incident: the agent may not run on it until released."""

    __tablename__ = "agent_owners"

    incident_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner: Mapped[str] = mapped_column(String(128))
