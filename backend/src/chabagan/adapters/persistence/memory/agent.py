"""In-memory AgentStore and SettingsStore (tests and memory:// runs)."""

from __future__ import annotations

import copy
from typing import Any


class InMemoryAgentStore:
    def __init__(self) -> None:
        self._runs: dict[str, dict[str, Any]] = {}
        self._steps: list[dict[str, Any]] = []
        self._routes: list[dict[str, Any]] = []
        self._owners: dict[str, str] = {}
        self._questions: list[dict[str, Any]] = []

    def next_run_id(self) -> str:
        return f"AGR-{len(self._runs) + 1:04d}"

    def save_run(self, run: dict[str, Any]) -> None:
        self._runs[run["id"]] = copy.deepcopy(run)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        run = self._runs.get(run_id)
        return copy.deepcopy(run) if run else None

    def runs(self, incident_id: str | None = None) -> list[dict[str, Any]]:
        return [copy.deepcopy(r) for r in self._runs.values() if incident_id in (None, r["incident_id"])]

    def add_step(self, step: dict[str, Any]) -> None:
        self._steps.append(copy.deepcopy(step))

    def steps(self, run_id: str) -> list[dict[str, Any]]:
        return sorted(
            (dict(s) for s in self._steps if s["agent_run_id"] == run_id), key=lambda s: s["step_no"]
        )

    def add_route(self, decision: dict[str, Any]) -> None:
        self._routes.append(copy.deepcopy(decision))

    def routes(self, run_id: str) -> list[dict[str, Any]]:
        return sorted(
            (dict(r) for r in self._routes if r["agent_run_id"] == run_id), key=lambda r: r["step_no"]
        )

    def set_owner(self, incident_id: str, owner: str | None) -> None:
        if owner is None:
            self._owners.pop(incident_id, None)
        else:
            self._owners[incident_id] = owner

    def owner(self, incident_id: str) -> str | None:
        return self._owners.get(incident_id)

    def ask(self, incident_id: str, question: str, asked_at: Any) -> int:
        qid = len(self._questions) + 1
        self._questions.append({"id": qid, "incident_id": incident_id, "question": question,
                                "asked_at": asked_at, "answer": None, "answered_by": None,
                                "answered_at": None})  # fmt: skip
        return qid

    def questions(self, incident_id: str) -> list[dict[str, Any]]:
        return [dict(q) for q in self._questions if q["incident_id"] == incident_id]

    def answer(self, question_id: int, answer: str, by: str, at: Any) -> dict[str, Any] | None:
        for q in self._questions:
            if q["id"] == question_id:
                q.update(answer=answer, answered_by=by, answered_at=at)
                return dict(q)
        return None


class InMemorySettings:
    def __init__(self) -> None:
        self._values: dict[str, Any] = {}

    def get(self, key: str, default: Any = None) -> Any:
        return copy.deepcopy(self._values.get(key, default))

    def set(self, key: str, value: Any, by: str) -> None:
        self._values[key] = copy.deepcopy(value)
