"""LangGraph runtime (R15, plan 4.15): START -> supervisor -> one specialist -> supervisor -> ... -> END.

The graph only routes. Every node calls the framework-free AgentCore (application/agent/supervisor.py), so
the LangGraph and sequential runtimes write the same events, steps and route decisions (ET-70e).
"""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from chabagan.application.agent.supervisor import AgentCore
from chabagan.application.agent.toolbox import RunContext
from chabagan.domain.agent import SPECIALISTS

RECURSION_LIMIT = 400


class GraphState(TypedDict, total=False):
    next: str | None


class LangGraphRuntime:
    name = "langgraph"

    def __init__(self, core: AgentCore) -> None:
        self.core = core

    def _graph(self, ctx: RunContext) -> Any:
        core = self.core

        def supervisor(_: GraphState) -> GraphState:
            return {"next": core.supervise(ctx)}

        def specialist(name: str) -> Any:
            def node(_: GraphState) -> GraphState:
                core.run_specialist(ctx, name)
                return {"next": None}

            return node

        graph = StateGraph(GraphState)
        graph.add_node("supervisor", supervisor)
        for name in SPECIALISTS:
            graph.add_node(name, specialist(name))
            graph.add_edge(name, "supervisor")  # every specialist returns to the supervisor
        graph.add_edge(START, "supervisor")
        routes = {name: name for name in SPECIALISTS} | {"end": END}
        graph.add_conditional_edges("supervisor", lambda s: s.get("next") or "end", routes)
        return graph.compile()

    def run(self, incident_id: str, *, max_steps: int | None = None) -> dict[str, Any]:
        ctx = self.core.begin(incident_id, runtime=self.name, max_steps=max_steps)
        self._graph(ctx).invoke({"next": None}, config={"recursion_limit": RECURSION_LIMIT})
        return self.core.result(ctx)
