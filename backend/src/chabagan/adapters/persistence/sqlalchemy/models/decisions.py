"""Ragib's decision tables (plan 5.4): plans, actions, approvals, executions, closures, learning."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from chabagan.adapters.persistence.sqlalchemy.base import Base

TZ = DateTime(timezone=True)


class PlanRow(Base):
    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    incident_id: Mapped[str] = mapped_column(String(32), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32))
    created_by: Mapped[str] = mapped_column(String(128))
    edited_from: Mapped[str | None] = mapped_column(String(32))
    rationale: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(TZ)
    approval_requested_at: Mapped[datetime | None] = mapped_column(TZ)


class PlanActionRow(Base):
    __tablename__ = "plan_actions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("plans.id"), index=True)
    ord: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(256))
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    args_hash: Mapped[str] = mapped_column(String(128))
    ladder_level: Mapped[str | None] = mapped_column(String(32))
    idempotency_class: Mapped[str] = mapped_column(String(32))
    reversible: Mapped[str] = mapped_column(String(8))  # yes | no | partly | n/a
    reversibility: Mapped[str] = mapped_column(Text, default="")
    blast_radius: Mapped[Any | None] = mapped_column(JSONB)
    required_autonomy: Mapped[str | None] = mapped_column(String(8))
    allowlisted: Mapped[bool] = mapped_column(Boolean, default=True)
    target_service: Mapped[str | None] = mapped_column(String(128))
    out_of_band: Mapped[bool] = mapped_column(Boolean, default=False)
    verdicts: Mapped[list] = mapped_column(JSONB, default=list)
    decision: Mapped[str] = mapped_column(String(16))  # allow|hold|refuse
    status: Mapped[str] = mapped_column(String(32))


class ApprovalRow(Base):
    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[str] = mapped_column(String(32), index=True)
    action_id: Mapped[str | None] = mapped_column(String(32))
    args_hash: Mapped[str] = mapped_column(String(128))
    decision: Mapped[str] = mapped_column(String(16))  # approved|rejected|escalated|edited
    actor: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(64))
    rationale: Mapped[str] = mapped_column(Text, default="")
    edit_diff: Mapped[Any | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(TZ)
    expires_at: Mapped[datetime | None] = mapped_column(TZ)


class ExecutionRow(Base):
    __tablename__ = "executions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    context_kind: Mapped[str] = mapped_column(String(16))  # incident|release
    context_id: Mapped[str] = mapped_column(String(32), index=True)
    action_id: Mapped[str] = mapped_column(String(32))
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    request_hash: Mapped[str] = mapped_column(String(128))
    actor: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16))  # queued|applied|failed|compensated|refused|reverted
    before_value: Mapped[str | None] = mapped_column(Text)
    after_value: Mapped[str | None] = mapped_column(Text)
    adapter: Mapped[str] = mapped_column(String(32))
    handle: Mapped[str | None] = mapped_column(String(128))
    evidence: Mapped[Any | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    queued_at: Mapped[datetime] = mapped_column(TZ)
    applied_at: Mapped[datetime | None] = mapped_column(TZ)


class VerificationRow(Base):
    __tablename__ = "verifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String(32), index=True)
    execution_id: Mapped[str | None] = mapped_column(String(32))
    evaluated_at: Mapped[datetime] = mapped_column(TZ)
    cause_removed: Mapped[bool] = mapped_column(Boolean)
    symptom_resolved: Mapped[bool] = mapped_column(Boolean)
    hold_ticks: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[str] = mapped_column(String(48))
    sli_before: Mapped[float | None]
    sli_after: Mapped[float | None]
    note: Mapped[str] = mapped_column(Text, default="")


class ClosureRow(Base):
    """Closure only with a verification; reopen keeps old rows."""

    __tablename__ = "closures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String(32), index=True)
    verification_id: Mapped[int] = mapped_column(Integer, nullable=False)
    closed_by: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(64))
    closed_at: Mapped[datetime] = mapped_column(TZ)
    recovery_summary: Mapped[str] = mapped_column(Text, default="")
    budget_consumed: Mapped[Any | None] = mapped_column(JSONB)
    budget_remaining: Mapped[Any | None] = mapped_column(JSONB)


class CorrectionRow(Base):
    __tablename__ = "corrections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    incident_id: Mapped[str] = mapped_column(String(32), index=True)
    target_kind: Mapped[str] = mapped_column(String(32))
    before: Mapped[Any | None] = mapped_column(JSONB)
    after: Mapped[Any | None] = mapped_column(JSONB)
    pattern: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(64))
    rationale: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TZ)


class ReviewRow(Base):
    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String(32), index=True)
    markdown: Mapped[str] = mapped_column(Text)
    generated_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TZ)


class OperatorQuestionRow(Base):
    __tablename__ = "operator_questions"
    __table_args__ = (UniqueConstraint("incident_id", "asked_at", name="uq_question_incident_time"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(String(32), index=True)
    question: Mapped[str] = mapped_column(Text)
    asked_at: Mapped[datetime] = mapped_column(TZ)
    answer: Mapped[str | None] = mapped_column(Text)
    answered_by: Mapped[str | None] = mapped_column(String(128))
    answered_at: Mapped[datetime | None] = mapped_column(TZ)
