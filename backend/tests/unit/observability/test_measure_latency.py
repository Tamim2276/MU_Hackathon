"""ET-104 — the latency report states route, percentile, concurrency, duration and method."""

from __future__ import annotations

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TOOL = Path(__file__).resolve().parents[4] / "tools" / "team" / "measure_latency.py"


def _tool():  # noqa: ANN202
    spec = importlib.util.spec_from_file_location("measure_latency", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_percentiles_use_nearest_rank() -> None:
    tool = _tool()
    values = [float(v) for v in range(1, 101)]
    assert (tool.percentile(values, 50), tool.percentile(values, 95), tool.percentile(values, 99)) == (
        50,
        95,
        99,
    )
    assert tool.percentile([], 95) is None


def test_report_contains_the_five_required_facts() -> None:
    tool = _tool()
    report = tool.summarize(
        [10.0, 20.0, 30.0],
        1,
        base="http://x",
        route="/incidents",
        method="GET",
        concurrency=10,
        seconds=60,
        role="sre_oncall",
    )
    for key in ("route", "percentiles_ms", "concurrency", "duration_s", "method", "measurement"):
        assert key in report
    assert report["requests"] == 4 and report["failed"] == 1
    assert "10 closed-loop clients" in report["measurement"] and "GET /incidents" in report["measurement"]


def test_run_against_a_local_server() -> None:
    class Ok(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = json.dumps([]).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Ok)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        report = _tool().run(f"http://127.0.0.1:{server.server_port}", "/incidents", 2, 0.3, "sre_oncall")
    finally:
        server.shutdown()
    assert report["failed"] == 0 and report["succeeded"] > 0 and report["percentiles_ms"]["p95"] is not None
