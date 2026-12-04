"""OpenTelemetry SelfTelemetry adapter (R13): spans go to the Collector over OTLP/HTTP.

Used when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set (A9 runs the Collector). Counters and histograms stay
in Prometheus (scraped by the Collector's prometheus receiver), so /metrics works either way.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from chabagan.adapters.observability.prom import PromTelemetry


class OtelTelemetry:
    """Spans through an OpenTelemetry tracer; metrics delegated to a PromTelemetry."""

    def __init__(
        self,
        service_name: str,
        instance_id: str,
        endpoint: str,
        metrics: PromTelemetry,
        tracer: Any | None = None,
    ) -> None:
        self.metrics = metrics
        self.registry = metrics.registry
        self._tracer = tracer or self._make_tracer(service_name, instance_id, endpoint)

    @staticmethod
    def _make_tracer(service_name: str, instance_id: str, endpoint: str) -> Any:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(
            resource=Resource.create({"service.name": service_name, "service.instance.id": instance_id})
        )
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces"))
        )
        return provider.get_tracer("chabagan")

    @contextmanager
    def span(self, name: str, **attributes: str) -> Iterator[None]:
        with (
            self._tracer.start_as_current_span(name, attributes=dict(attributes)),
            self.metrics.span(name, **attributes),
        ):
            yield

    def count(self, name: str, value: int = 1, **labels: str) -> None:
        self.metrics.count(name, value, **labels)

    def observe(self, name: str, value: float, **labels: str) -> None:
        self.metrics.observe(name, value, **labels)

    def render(self) -> bytes:
        return self.metrics.render()
