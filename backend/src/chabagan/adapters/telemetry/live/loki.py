"""LogQuery over Loki (R7/R9 live path). Logs arrive through the Collector's OTLP pipeline with
`service_name` as a label and the replay's `run_id` as structured metadata.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from chabagan.adapters.telemetry.live.http import Backend
from chabagan.application.ports.telemetry import QueryResult
from chabagan.domain.telemetry.models import LogLine

LIMIT = 500


def logql(run_id: str, service: str | None, trace_id: str | None, contains: str | None) -> str:
    stream = f'{{service_name="{service}"}}' if service else '{service_name=~".+"}'
    query = f'{stream} | run_id="{run_id}"'
    if trace_id:
        query += f' | trace_id="{trace_id}"'
    if contains:
        query += f' |= "{contains}"'
    return query


class LokiLogs:
    backend_name = "loki"

    def __init__(self, backend: Backend) -> None:
        self.backend = backend

    def logs(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        service: str | None = None,
        trace_id: str | None = None,
        contains: str | None = None,
    ) -> QueryResult[LogLine]:
        query = logql(run_id, service, trace_id, contains)
        body = self.backend.get_json(
            "/loki/api/v1/query_range",
            {
                "query": query,
                "start": int(start.timestamp() * 1e9),
                "end": int(end.timestamp() * 1e9),
                "limit": LIMIT,
                "direction": "forward",
            },
        )
        items: list[LogLine] = []
        for stream in (body.get("data") or {}).get("result", []):
            labels: dict[str, Any] = dict(stream.get("stream") or {})
            for entry in stream.get("values", []):
                ts_ns, line = entry[0], entry[1]
                meta = dict(entry[2]) if len(entry) > 2 and isinstance(entry[2], dict) else {}
                attrs = {**labels, **meta}
                items.append(
                    LogLine(
                        run_id=run_id,
                        ref=str(attrs.get("log_ref") or f"LOKI-{len(items) + 1:04d}"),
                        ts=datetime.fromtimestamp(int(ts_ns) / 1e9, UTC),
                        service=attrs.get("service_name"),
                        level=attrs.get("severity_text") or attrs.get("level"),
                        message=line,  # untrusted text: wrapped by the input guardrail before any AI sees it
                        trace_id=attrs.get("trace_id"),
                        request_id=attrs.get("request_id"),
                        response_flags=attrs.get("response_flags"),
                        reporter=attrs.get("reporter"),
                        upstream_cluster=attrs.get("upstream_cluster"),
                        attributes=attrs,
                    )
                )
        gaps = [] if items else [f"no log lines for {query}"]
        if len(items) >= LIMIT:
            gaps.append(f"result capped at {LIMIT} lines")
        return QueryResult(items, self.backend_name, query, gaps=gaps)
