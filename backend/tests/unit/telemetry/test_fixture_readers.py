"""Y2 S1/S4 — fixture readers: Part I, corrected, advanced (counters, OTLP, 4 change sources)."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.adapters.telemetry.fixture.otlp import attributes
from chabagan.adapters.telemetry.fixture.part1 import FixtureError, read_compact
from chabagan.domain.attribution.principals import classify_principal
from chabagan.domain.telemetry.objects import (
    object_from_path,
    object_from_resource,
    same_object,
    service_from_cluster,
)
from chabagan.domain.telemetry.run import world_seed

REPO = Path(__file__).resolve().parents[4]
FIXTURES = REPO / "fixtures"
CAT = FixtureCatalogue(FIXTURES)
PART1_KEYS = {
    "request_observations": "request_observations",
    "metric_series": "metric_series",
    "log_lines": "log_lines",
    "trace_spans": "trace_spans",
    "config_revisions": "change_events",
}


@pytest.mark.parametrize("reading", ["part1", "corrected"])
def test_counts_equal_index_json(reading: str) -> None:
    entries = [e for e in CAT.entries() if e.reading == reading]
    assert len(entries) == 8
    for entry in entries:
        counts = CAT.load(entry.scenario, reading).counts()
        raw = json.loads((FIXTURES / entry.file).read_text(encoding="utf-8"))
        # the corrected index carries no counts, so corrected is checked against the file itself
        expected = entry.counts
        for idx_key, our_key in PART1_KEYS.items():
            in_file = raw[idx_key]["rows"] if idx_key == "request_observations" else raw[idx_key]
            assert counts[our_key] == len(in_file), (entry.scenario, idx_key)
            if reading == "part1":  # corrected files add records (e.g. A revision, D metric)
                assert counts[our_key] == expected[idx_key], (entry.scenario, idx_key)


def test_first_request_is_req_00001_at_window_start() -> None:
    b = CAT.load("A", "part1")
    first = b.requests[0]
    assert first.id == "REQ-00001" and first.seq == 1
    assert first.ts == b.window_start == datetime(2026, 12, 2, 20, 0, tzinfo=UTC)
    assert b.requests[-1].id == f"REQ-{len(b.requests):05d}"
    assert b.requests[-1].ts == b.window_start + timedelta(seconds=299)


def test_corrected_a_has_the_extra_revision_with_the_same_sha() -> None:
    part1 = CAT.load("A", "part1").changes
    corrected = CAT.load("A", "corrected").changes
    assert len(corrected) == len(part1) + 1
    latest = sorted(corrected, key=lambda c: c.at)[-2:]
    assert latest[0].sha == latest[1].sha
    assert {c.field for c in latest} == {
        "trafficPolicy.connectionPool.tcp.maxConnections",
        "trafficPolicy.connectionPool.http.http1MaxPendingRequests",
    }
    # effective time is the sync time; commit and merge are kept separately (erratum 10)
    assert all(c.at == c.synced_at and c.committed_at < c.merged_at < c.synced_at for c in latest)


def test_revision_maps_to_change_event_with_principal_kind() -> None:
    ch = CAT.load("A", "part1").changes[0]
    assert ch.source == "git" and ch.target == "DestinationRule/ledger-service"
    assert ch.author is not None and ch.author.kind == "human"
    assert ch.raw["id"] == ch.ref


def test_corrected_logs_keep_structured_fields_and_raw_message() -> None:
    log = CAT.load("A", "corrected").logs[0]
    assert log.response_flags == "UO" and log.reporter == "source"
    assert "reset reason: overflow" in log.message
    assert log.attributes.get("upstream") == "ledger-service"  # parsed from the JSON message


def test_part1_spans_have_no_string_none_parent() -> None:
    spans = CAT.load("A", "part1").spans
    assert spans[0].parent_span_id is None and spans[0].kind == "SERVER" and spans[0].status == "ERROR"


def test_advanced_i_has_20_series_of_4320_points_with_nulls() -> None:
    b = CAT.load("I", "advanced")
    assert len(b.counters) == 20
    assert all(len(c.values) == 4320 for c in b.counters)
    assert any(c.missing_points for c in b.counters)
    assert {c.kind for c in b.counters} == {"counter", "gauge"}
    assert any("missing point" in g for g in b.gaps)


def test_advanced_counts_equal_index_json() -> None:
    for e in [x for x in CAT.entries() if x.reading in ("advanced", "variant")]:
        b = CAT.load(e.scenario, e.reading)
        assert len(b.counters) == e.counts["counter_series"], e.scenario
        assert len(b.spans) == e.counts["otlp_spans"], e.scenario
        assert len(b.logs) == e.counts["otlp_logs"], e.scenario
        assert len(b.changes) == e.counts["change_events"], e.scenario
        assert sorted({c.source for c in b.changes}) == sorted(e.counts["change_sources"]), e.scenario


def test_otlp_vendor_names_are_translated() -> None:
    attrs = attributes(
        [
            {"key": "Service_Name", "value": {"stringValue": "payments-api"}},
            {"key": "http.status_code", "value": {"intValue": "503"}},
        ]
    )
    assert attrs == {"service.name": "payments-api", "http.response.status_code": 503}
    spans = CAT.load("I", "advanced").spans
    assert all("http.status_code" not in s.attributes for s in spans)
    assert {s.kind for s in spans} <= {"SERVER", "CLIENT", "INTERNAL"}
    logs = CAT.load("I", "advanced").logs
    assert all(x.service for x in logs)  # Service_Name on the record or service.name on the resource


def test_change_events_from_four_sources_map_to_one_shape() -> None:
    changes = CAT.load("K", "advanced").changes
    by_source = {c.source for c in changes}
    assert by_source == {"git", "gitops", "k8s_audit", "feature_flag"}
    audit = [c for c in changes if c.source == "k8s_audit" and c.object_name == "ledger-limits"][0]
    assert audit.target == "ConfigMap/ledger-limits" and audit.author.kind == "human"
    flag = [c for c in changes if c.source == "feature_flag"][0]
    assert flag.target.startswith("FeatureFlag/")
    assert all(c.ref.startswith("EVT-") for c in changes)


def test_principals_are_classified_by_rule() -> None:
    assert classify_principal("ci-bot@kolapata.example").kind == "bot"
    assert classify_principal("renovate[bot]@x.example").kind == "bot"
    assert classify_principal("system:serviceaccount:ops:cha-bagan-ops").kind == "service_account"
    assert classify_principal("farhana.akter@kolapata.example").kind == "human"
    assert classify_principal("abbott@kolapata.example").kind == "human"  # "bot" inside a word is not a bot
    assert classify_principal("ops-console").kind == "unknown"
    assert classify_principal(None) is None


def test_object_names_are_normalised_exactly() -> None:  # ET-12 (no fuzzy matching)
    assert (
        service_from_cluster("outbound|8080||ledger-service.payments.svc.cluster.local") == "ledger-service"
    )
    assert object_from_path("destinationrules/ledger-service.yaml") == ("DestinationRule", "ledger-service")
    assert object_from_path("envoyfilters/gateway-local-ratelimit.yaml") == (
        "EnvoyFilter",
        "gateway-local-ratelimit",
    )
    assert object_from_resource("destinationrule/ledger-service") == ("DestinationRule", "ledger-service")
    assert object_from_path("(history rewritten)") == (None, None)
    assert not same_object("fx-rates-service", "fx-rates-cache")
    assert same_object("ledger-service", "ledger-service ")


def test_unknown_service_is_kept_and_flagged(tmp_path: Path) -> None:  # ET-13
    data = json.loads((FIXTURES / "scenario-A.compact.json").read_text(encoding="utf-8"))
    data = copy.deepcopy(data)
    data["request_observations"]["rows"][5][2] = "payments-apii"
    f = tmp_path / "scenario-A.compact.json"
    f.write_text(json.dumps(data), encoding="utf-8")
    b = read_compact(f, kind="part1", reading="part1")
    assert b.requests[5].service == "payments-apii"
    assert b.unknown_services == ["payments-apii"]
    assert any("payments-apii" in g and "not mapped" in g for g in b.gaps)


def test_world_seed_uses_latest_value_per_field() -> None:
    seed = world_seed(CAT.load("A", "corrected").changes)
    assert ("DestinationRule/ledger-service", "trafficPolicy.connectionPool.tcp.maxConnections", "20") in seed
    assert (
        "DestinationRule/ledger-service",
        "trafficPolicy.connectionPool.http.http1MaxPendingRequests",
        "10",
    ) in seed
    assert len(seed) == 2


def test_unknown_scenario_and_bad_file_are_named(tmp_path: Path) -> None:
    with pytest.raises(FixtureError, match="Z"):
        CAT.load("Z", "part1")
    bad = tmp_path / "x.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(FixtureError, match="x.json"):
        read_compact(bad, kind="part1", reading="part1")
