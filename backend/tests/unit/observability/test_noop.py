from chabagan.adapters.observability.noop import NoopTelemetry
from chabagan.application.ports.self_telemetry import SelfTelemetry


def test_noop_satisfies_the_port_and_does_nothing() -> None:
    telemetry: SelfTelemetry = NoopTelemetry()
    with telemetry.span("stage.observe", incident_id="INC-TEST"):
        telemetry.count("requests_total", route="/healthz")
        telemetry.observe("latency_ms", 1.5, route="/healthz")
