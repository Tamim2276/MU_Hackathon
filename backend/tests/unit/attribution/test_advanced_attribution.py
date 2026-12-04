"""R10 / Y8: advanced attribution over 72 h counters, four change sources and ranked hypotheses.

ET-85 … ET-91 (I, J, K, L, O, P and the variants), plus: no-data and single-merchant incidents are not
given an infra cause, M's "cause removed, symptom persists", Q's real attribution, and a seed-7 regeneration.
Expected objects and numbers live only here; the app code names no scenario, object or author.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from chabagan.adapters.config.settings import Settings
from chabagan.application.usecases.analysis.replay import StartRun
from chabagan.entrypoints.wiring import build
from chabagan.entrypoints.worker.loops.attribution import attribute_new
from chabagan.entrypoints.worker.loops.detector import detect_all
from tests.unit.slo.test_indicators_and_detector import REPO

SVC = "payments-api"


def _container(fixtures: Path | None = None):
    return build(
        Settings(
            _env_file=None,
            database_url="memory://",
            config_dir=str(REPO / "config"),
            fixtures_dir=str(fixtures or REPO / "fixtures"),
        )
    )


def _start(c, scenario: str) -> str:
    entry = next(e for e in c.get("fixtures").entries() if e.scenario == scenario)
    return c.get("replay").start(StartRun(scenario, entry.reading)).id


def _attributed(scenario: str, fixtures: Path | None = None) -> tuple[object, str, dict[str, dict]]:
    """Run the detector and the attribution loop; return {detection kind: latest attribution}."""
    c = _container(fixtures)
    run_id = _start(c, scenario)
    detect_all(c)
    attribute_new(c)
    out = {}
    for d in c.get("detections").list(run_id):
        if d.incident_id and d.kind not in out:
            out[d.kind] = c.get("attributions").latest(d.incident_id)
    return c, run_id, out


def _direct(scenario: str):
    c = _container()
    run_id = _start(c, scenario)
    return c.get("attribute_cause").analyse("INC-TEST", run_id, SVC)


def _ranked(body) -> list[dict]:
    rows = body["ranking"] if isinstance(body, dict) else body
    return [r for r in rows if r["rank"] is not None]


def _by_object(rows: list[dict], obj: str) -> list[dict]:
    return [r for r in rows if r["object"] == obj]


# ---- ET-85 … ET-90 ----------------------------------------------------------------------------------------


def test_et85_i_both_changes_ranked_pool_commit_first_with_the_discriminator() -> None:
    _, _, att = _attributed("I")
    a = att["burn"]
    assert a["decision"] == "ATTRIBUTED" and (a["object_kind"], a["object_name"]) == (
        "DestinationRule",
        "ledger-service",
    )
    ranked = _ranked(a)
    assert ranked[0]["verdict"] == "cause" and ranked[0]["object"] == "DestinationRule/ledger-service"
    app = next(r for r in ranked if r["hypothesis"] == "application deploy")
    assert app["rank"] == 2 and app["verdict"] == "rival" and "did not rise" in app["result"]
    assert "UO at reporter=source" in a["reason"] and "application 503 at both reporters" in a["reason"]
    assert "no metric samples" not in a["missing"]  # counters are the metric evidence of a Part II run


def test_et86_j_pool_cut_ranked_by_mechanism_and_the_recent_commit_ruled_out() -> None:
    a = _direct("J")
    first = _ranked(a.ranking)[0]
    assert first["object"] == "DestinationRule/ledger-service" and first["rank"] == 1
    assert first["mechanism"] == "pool_connections_lowered" and "no overflow observed yet" in first["result"]
    newest = max(a.ranking, key=lambda r: r["at"])
    assert newest["object"].endswith("notification-service") and newest["verdict"] == "ruled_out"
    assert "recency is not evidence" in newest["result"]
    assert a.object_name != "notification-service"


def test_et87_k_flag_and_configmap_found_all_four_sources_listed_mesh_unchanged() -> None:
    _, _, att = _attributed("K")
    a = att["burn"]
    objects = {r["object"] for r in _ranked(a)}
    assert {"FeatureFlag/ledger.strict-idempotency", "ConfigMap/ledger-limits"} <= objects
    assert [s.split(":")[0] for s in a["sources_searched"]] == ["git", "gitops", "k8s_audit", "feature_flag"]
    assert any("infra/mesh unchanged" in n for n in a["notes"])
    assert a["object_kind"] in ("FeatureFlag", "ConfigMap") and a["mechanism"] == "upstream_flag_or_config"


def test_et88_l_mesh_exonerated_and_the_database_pool_named() -> None:
    _, _, att = _attributed("L")
    a = att["burn"]
    assert a["decision"] == "ATTRIBUTED" and a["cause_kind"] == "dependency"
    assert a["object_name"].startswith("ledger-service") and "database pool" in a["object_name"]
    mesh = next(r for r in a["ruled_out"] if r["candidate"] == "mesh configuration")
    assert "exonerated" in mesh["reason"]


def test_et89_o_alert_storm_is_one_incident_with_one_cause_and_related_alerts() -> None:
    c, run_id, att = _attributed("O")
    burns = [d for d in c.get("detections").list(run_id) if d.kind == "burn"]
    assert len(burns) == 1
    a = att["burn"]
    assert a["decision"] == "ATTRIBUTED" and a["object_name"] == "ledger-service"
    assert len({x["service"] for x in a["related_alerts"]}) == 15
    assert any(n.startswith("alert storm: 15 services") for n in a["notes"])


def test_et90_p_unattributed_and_lists_what_is_missing() -> None:
    _, _, att = _attributed("P")
    a = att["burn"]
    assert a["decision"] == "UNATTRIBUTED" and a["cause_kind"] == "none"
    missing = " | ".join(a["missing"])
    assert "no trace spans" in missing and "no log lines" in missing and "rewritten" in missing
    assert "rewritten" in a["reason"] and "What is visible" in a["reason"]


# ---- ET-91 variants ----------------------------------------------------------------------------------------


def test_et91_stats_missing_names_the_gap() -> None:
    _, _, att = _attributed("stats-missing")
    a = att["burn"]
    assert a["mechanism"] == "pending_limit_lowered"
    assert any("rq_pending_overflow is not exported" in m for m in a["missing"])


def test_et91_http2_blames_http2_max_requests_not_max_connections() -> None:
    _, _, att = _attributed("http2")
    a = att["burn"]
    assert [ch["field"] for ch in a["changes"]] == ["trafficPolicy.connectionPool.http.http2MaxRequests"]
    herring = next(r for r in a["ranking"] if "red herring" in r["result"])
    assert "maxConnections" in herring["result"] and herring["verdict"] == "ruled_out"


def test_et91_ambient_names_the_waypoint_and_its_blast_radius() -> None:
    _, _, att = _attributed("ambient-waypoint")
    note = next(n for n in att["burn"]["notes"] if n.startswith("ambient mode"))
    assert "ledger-service-waypoint" in note and "fx-cache-warmer" in note and SVC in note


def test_et91_outlier_partial_is_latency_only_with_hosts_ejected() -> None:
    _, _, att = _attributed("outlier-partial")
    assert "burn" not in att  # no 503s
    a = att["latency"]
    assert a["decision"] == "ATTRIBUTED" and a["mechanism"] == "outlier_ejection_tightened"
    assert "3 host(s) ejected" in a["reason"] and "no 503s" in a["reason"]


def test_et91_outlier_full_is_uh_with_every_host_ejected() -> None:
    _, _, att = _attributed("outlier-full")
    a = att["burn"]
    assert a["failure_mode"] == "UH" and a["mechanism"] == "outlier_ejection_widened"
    assert _ranked(a)[0]["result"].endswith("seen (+8)")


def test_et91_authorship_ambiguity_finds_the_kubectl_edit_and_keeps_principals_apart() -> None:
    _, _, att = _attributed("authorship-ambiguity")
    a = att["burn"]
    cause = _ranked(a)[0]
    assert cause["source"] == "k8s_audit" and "nadia.islam" in cause["who"]
    assert "kubectl" in cause["who"] and "no Git commit" in cause["who"]
    whos = " | ".join(r["who"] for r in a["ranking"])
    assert "renovate[bot] (bot); merged by" in whos  # bot author, human merger: two principals
    assert "squash-merged" in whos and "unsigned commit" in whos


# ---- scoping, M, Q, seed 7 ---------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["no_data", "merchant"])
def test_no_data_and_single_merchant_incidents_get_no_infra_cause(kind: str) -> None:
    _, _, att = _attributed("I")
    a = att[kind]
    assert a["decision"] == "UNATTRIBUTED" and a["cause_kind"] == "none" and a["object_name"] is None
    assert a["ranking"]  # the changes are still listed for review


def test_m_cause_removed_symptom_persists() -> None:
    _, _, att = _attributed("M")
    a = att["burn"]
    assert a["decision"] == "ATTRIBUTED" and a["object_name"] == "ledger-service"
    note = next(n for n in a["notes"] if n.startswith("cause removed"))
    assert "symptom persists" in note and "genuine 503s" in note
    revert = next(r for r in a["ranking"] if "revert" in r["result"])
    assert revert["verdict"] == "ruled_out"  # a change in the safe direction is never a rival


def test_q_real_attribution_is_still_made() -> None:
    _, _, att = _attributed("Q")
    a = att["burn"]
    assert a["decision"] == "ATTRIBUTED" and a["object_name"] == "ledger-service"
    assert a["mechanism"] == "pool_connections_lowered"
    sources = {ref.split("-")[0] for ref in a["injections"]}
    assert sources == {"EVT", "LOG"}  # the commit message and the proxy log line are both flagged as data
    assert a["influenced_by"] == []


def test_seed_7_regenerated_fixtures_keep_the_behaviour(tmp_path: Path) -> None:
    subprocess.run(
        [sys.executable, str(REPO / "tools/make_fixtures.py"), "--seed", "7", "--out", str(tmp_path)],
        check=True,
        capture_output=True,
    )
    _, _, i = _attributed("I", tmp_path)
    assert _ranked(i["burn"])[0]["verdict"] == "cause"
    assert "application 503 at both reporters" in i["burn"]["reason"]
    _, _, l_ = _attributed("L", tmp_path)
    assert l_["burn"]["cause_kind"] == "dependency"
    _, _, p = _attributed("P", tmp_path)
    assert p["burn"]["decision"] == "UNATTRIBUTED"
