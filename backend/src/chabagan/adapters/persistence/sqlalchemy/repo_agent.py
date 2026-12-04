"""PostgreSQL AgentStore and SettingsStore (system_settings); each call is its own short transaction."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import sessionmaker

from chabagan.adapters.persistence.sqlalchemy.models.agent import (
    AgentOwnerRow,
    AgentRouteDecisionRow,
    AgentRunRow,
    AgentStepRow,
)
from chabagan.adapters.persistence.sqlalchemy.models.decisions import OperatorQuestionRow
from chabagan.adapters.persistence.sqlalchemy.models.incidents import SystemSettingRow


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _question(q: OperatorQuestionRow) -> dict[str, Any]:
    return {"id": q.id, "incident_id": q.incident_id, "question": q.question, "asked_at": _iso(q.asked_at),
            "answer": q.answer, "answered_by": q.answered_by, "answered_at": _iso(q.answered_at)}  # fmt: skip


class SqlAgentStore:
    def __init__(self, session_factory: sessionmaker) -> None:
        self._sessions = session_factory

    def next_run_id(self) -> str:
        with self._sessions() as s:
            count = s.scalar(select(func.count()).select_from(AgentRunRow)) or 0
        return f"AGR-{count + 1:04d}"

    def save_run(self, run: dict[str, Any]) -> None:
        with self._sessions.begin() as s:
            s.execute(
                insert(AgentRunRow)
                .values(id=run["id"], incident_id=run["incident_id"], status=run["status"], body=run)
                .on_conflict_do_update(index_elements=["id"], set_={"status": run["status"], "body": run})
            )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._sessions() as s:
            row = s.get(AgentRunRow, run_id)
            return dict(row.body) if row else None

    def runs(self, incident_id: str | None = None) -> list[dict[str, Any]]:
        q = select(AgentRunRow).order_by(AgentRunRow.id)
        if incident_id is not None:
            q = q.where(AgentRunRow.incident_id == incident_id)
        with self._sessions() as s:
            return [dict(r.body) for r in s.scalars(q)]

    def add_step(self, step: dict[str, Any]) -> None:
        with self._sessions.begin() as s:
            s.add(AgentStepRow(agent_run_id=step["agent_run_id"], step_no=step["step_no"], body=step))

    def steps(self, run_id: str) -> list[dict[str, Any]]:
        q = select(AgentStepRow).where(AgentStepRow.agent_run_id == run_id).order_by(AgentStepRow.step_no)
        with self._sessions() as s:
            return [dict(r.body) for r in s.scalars(q)]

    def add_route(self, decision: dict[str, Any]) -> None:
        with self._sessions.begin() as s:
            s.add(
                AgentRouteDecisionRow(
                    agent_run_id=decision["agent_run_id"], step_no=decision["step_no"], body=decision
                )
            )

    def routes(self, run_id: str) -> list[dict[str, Any]]:
        q = (
            select(AgentRouteDecisionRow)
            .where(AgentRouteDecisionRow.agent_run_id == run_id)
            .order_by(AgentRouteDecisionRow.step_no)
        )
        with self._sessions() as s:
            return [dict(r.body) for r in s.scalars(q)]

    def set_owner(self, incident_id: str, owner: str | None) -> None:
        with self._sessions.begin() as s:
            if owner is None:
                row = s.get(AgentOwnerRow, incident_id)
                if row is not None:
                    s.delete(row)
                return
            s.execute(
                insert(AgentOwnerRow)
                .values(incident_id=incident_id, owner=owner)
                .on_conflict_do_update(index_elements=["incident_id"], set_={"owner": owner})
            )

    def owner(self, incident_id: str) -> str | None:
        with self._sessions() as s:
            row = s.get(AgentOwnerRow, incident_id)
            return row.owner if row else None

    def ask(self, incident_id: str, question: str, asked_at: Any) -> int:
        with self._sessions.begin() as s:
            row = OperatorQuestionRow(incident_id=incident_id, question=question, asked_at=asked_at)
            s.add(row)
            s.flush()
            return int(row.id)

    def questions(self, incident_id: str) -> list[dict[str, Any]]:
        q = select(OperatorQuestionRow).where(OperatorQuestionRow.incident_id == incident_id)
        with self._sessions() as s:
            return [_question(r) for r in s.scalars(q.order_by(OperatorQuestionRow.id))]

    def answer(self, question_id: int, answer: str, by: str, at: Any) -> dict[str, Any] | None:
        with self._sessions.begin() as s:
            row = s.get(OperatorQuestionRow, question_id)
            if row is None:
                return None
            row.answer, row.answered_by, row.answered_at = answer, by, at
            return _question(row)


class SqlSettings:
    def __init__(self, session_factory: sessionmaker) -> None:
        self._sessions = session_factory

    def get(self, key: str, default: Any = None) -> Any:
        with self._sessions() as s:
            row = s.get(SystemSettingRow, key)
            return row.value if row is not None else default

    def set(self, key: str, value: Any, by: str) -> None:
        with self._sessions.begin() as s:
            s.execute(
                insert(SystemSettingRow)
                .values(key=key, value=value, updated_by=by)
                .on_conflict_do_update(
                    index_elements=["key"], set_={"value": value, "updated_by": by, "updated_at": func.now()}
                )
            )
