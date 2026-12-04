"""Y5 S6 — /evidence, /observations, /revisions, /query, and the attribution loop."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from chabagan.domain.attribution.query import parse
from chabagan.domain.shared.errors import ValidationFailed
from chabagan.entrypoints.api.app import create_app
from chabagan.entrypoints.wiring.analysis import container_dep
from chabagan.entrypoints.worker.loops.attribution import attribute_new
from tests.unit.slo.test_indicators_and_detector import _container, _replay_to_end


@pytest.fixture(scope="module")
def world():
    """One container with scenario A replayed, detected and attributed by the worker loop."""
    c = _container()
    c.provide("incident_command", lambda c: c.get("incident_service"))
    run_id = _replay_to_end(c, "A")
    assert attribute_new(c) >= 1
    assert attribute_new(c) == 0  # once per incident
    return c, run_id


@pytest.fixture(scope="module")
def client(world) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[container_dep] = lambda: world[0]
    yield TestClient(app)


def _incident(world) -> str:
    c, run_id = world
    return next(r.incident_id for r in c.get("detections").list(run_id) if r.incident_id)


def _error(resp) -> dict:
    body = resp.json()
    return body.get("detail", body)


# ---- the attribution loop and the incident's evidence ----------------------------------------------------


def test_loop_attributes_the_incident_and_evidence_is_served(world, client) -> None:
    inc = _incident(world)
    body = client.get("/evidence", params={"incident_id": inc}).json()
    assert body["decision"] == "ATTRIBUTED" and body["object_name"] == "ledger-service"
    assert body["id"].startswith("ATT-")
    assert client.get(f"/attributions/{body['id']}").json()["id"] == body["id"]
    assert world[0].get("incident_service").get(inc)["status"] == "ATTRIBUTED"


def test_every_evidence_link_opens_and_its_query_finds_the_item(world, client) -> None:  # R9
    c, run_id = world
    body = c.get("evidence_reader").for_incident(_incident(world))
    linked = [i for i in body["evidence"] if i["ref"]]
    assert {i["kind"] for i in linked} >= {"metric", "log", "span", "change"}
    for item in linked:
        one = client.get(f"/evidence/{run_id}/{item['ref']}")
        assert one.status_code == 200, item
        got = one.json()
        assert got["kind"] == item["kind"] and got["query"] == item["query"]
        assert any(x["attribution_id"] == body["id"] for x in got["cited_by"])
        res = client.get("/query", params={"run_id": run_id, "q": item["query"]})
        assert res.status_code == 200, (item["query"], res.json())
        assert item["ref"] in res.json()["refs"], item["query"]


def test_log_and_change_items_are_marked_untrusted(world, client) -> None:
    _, run_id = world
    assert client.get(f"/evidence/{run_id}/LOG-A1").json()["untrusted_fields"] == ["message"]
    change = client.get(f"/evidence/{run_id}/CFG-014").json()
    assert change["kind"] == "change" and change["untrusted_fields"] == ["message"]


def test_span_item_shows_parent_and_children(world, client) -> None:
    _, run_id = world
    span = client.get(f"/evidence/{run_id}/SPN-A3").json()
    assert span["kind"] == "span" and span["related"]["trace"]


def test_request_rows_have_evidence_links_too(world, client) -> None:
    _, run_id = world
    got = client.get(f"/evidence/{run_id}/REQ-00001").json()
    assert got["kind"] == "request" and got["item"]["seq"] == 1


def test_unknown_ref_run_and_attribution_are_404_with_the_error_body(world, client) -> None:
    _, run_id = world
    for url in (f"/evidence/{run_id}/MET-NOPE", "/evidence/RUN-9999/MET-A1", "/attributions/ATT-9999"):
        resp = client.get(url)
        assert resp.status_code == 404 and _error(resp)["error"] == "NOT_FOUND", url
    assert client.get("/evidence", params={"incident_id": "INC-9999"}).status_code == 404


# ---- observations and revisions ------------------------------------------------------------------------


def test_observations_are_paged_and_filtered(world, client) -> None:
    _, run_id = world
    page = client.get("/observations", params={"run_id": run_id, "kind": "requests", "limit": 50}).json()
    assert len(page["items"]) == 50 and page["total"] > 50 and page["query"]
    logs = client.get(
        "/observations", params={"run_id": run_id, "kind": "logs", "service": "payments-api"}
    ).json()
    assert logs["items"] and all(x["service"] == "payments-api" for x in logs["items"])
    assert logs["untrusted_fields"] == ["message"]
    spans = client.get(
        "/observations", params={"run_id": run_id, "kind": "spans", "trace_id": "tr-a01"}
    ).json()
    assert spans["items"] and {s["trace_id"] for s in spans["items"]} == {"tr-a01"}


def test_observations_validate_their_input(world, client) -> None:
    _, run_id = world
    assert client.get("/observations", params={"run_id": run_id, "kind": "nope"}).status_code == 422
    bad = client.get(
        "/observations",
        params={"run_id": run_id, "from": "2026-12-03T02:05:00+06:00", "to": "2026-12-03T02:00:00+06:00"},
    )
    assert bad.status_code == 422 and _error(bad)["error"] == "VALIDATION_FAILED"


def test_revisions_show_author_times_and_filter_by_object(world, client) -> None:
    _, run_id = world
    body = client.get(
        "/revisions", params={"run_id": run_id, "object": "DestinationRule/ledger-service"}
    ).json()
    refs = [r["ref"] for r in body["items"]]
    assert refs == ["CFG-009", "CFG-014", "CFG-014b"]
    cut = body["items"][1]
    assert cut["author"]["kind"] == "human" and cut["synced_at"] and cut["effective_at"] == cut["synced_at"]
    assert body["untrusted_fields"] == ["message"] and "git" in body["sources"]
    none = client.get("/revisions", params={"run_id": run_id, "path": "virtualservices/"}).json()
    assert none["total"] == 0


# ---- the query language --------------------------------------------------------------------------------


def test_parse_reads_every_query_shape() -> None:
    m = parse('sum(increase(envoy_cluster_upstream_cx_overflow{cluster="a|b"})) '
              "[2026-12-03T02:00:00+06:00 .. 2026-12-03T02:05:00+06:00]")  # fmt: skip
    assert (m.kind, m.name, m.selectors) == (
        "metric",
        "envoy_cluster_upstream_cx_overflow",
        {"cluster": "a|b"},
    )
    assert m.start and m.end
    log = parse('logs{service="payments-api"} | trace_id="tr-a01"', "logql")
    assert (log.kind, log.selectors, log.filters) == (
        "log",
        {"service": "payments-api"},
        {"trace_id": "tr-a01"},
    )
    assert parse('spans{trace_id="t",span_id="s"}', "traceql").kind == "span"
    assert parse('changes{object="DestinationRule/x"}', "sql").selectors == {"object": "DestinationRule/x"}


@pytest.mark.parametrize(
    ("q", "lang"),
    [("DROP TABLE runs", None), ('logs{service="x"}', "promql"), ("x{} [yesterday .. now]", None)],
)
def test_parse_refuses_what_it_cannot_run(q, lang) -> None:
    with pytest.raises(ValidationFailed):
        parse(q, lang)


def test_query_endpoint_reports_validation_errors(world, client) -> None:
    _, run_id = world
    resp = client.get("/query", params={"run_id": run_id, "q": "DROP TABLE runs"})
    assert resp.status_code == 422 and _error(resp)["error"] == "VALIDATION_FAILED"
    assert client.get("/query", params={"run_id": run_id, "q": "x{}", "lang": "cobol"}).status_code == 422
