"""Y5 S1 — failure-mode classifier: HTTP code x Envoy flag x reporter (BUILD_PLAN 4.9)."""

from __future__ import annotations

from pathlib import Path

import pytest

from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue
from chabagan.domain.attribution.failure_modes import (
    CATALOGUE,
    MODES,
    FailureObservation,
    classify,
    failure_signature,
    from_log,
    from_span,
)

REPO = Path(__file__).resolve().parents[4]
CAT = FixtureCatalogue(REPO / "fixtures")


def obs(ref, status, flag=None, reporter="source", service="payments-api", upstream="ledger-service", **kw):
    return FailureObservation(
        ref=ref,
        kind="span",
        service=service,
        upstream=upstream if reporter == "source" else None,
        http_status=status,
        flag=flag,
        reporter=reporter,
        **kw,
    )


# ---- one call -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "flag", "reporter", "expected"),
    [
        (503, "UO", "source", "UO"),
        (503, "UH", "source", "UH"),
        (504, "UT", "source", "UT"),
        (503, "URX", "source", "URX"),
        (503, "UC", "destination", "UC"),
        (429, "RL", "destination", "RL"),
        (503, "-", "destination", "NONE"),  # the upstream answered 503 itself
        (503, "-", "source", "UNKNOWN"),  # caller only: could be propagated, cannot tell alone
        (503, None, "unknown", "UNKNOWN"),
        (429, None, "destination", "UNKNOWN"),  # a 429 without RL is not the mesh limiter
        (200, "-", "destination", "UNKNOWN"),  # success is never a failure mode
    ],
)
def test_classify_one_call(status, flag, reporter, expected) -> None:
    mode = classify(status, flag, reporter)
    assert mode.code == expected
    assert mode.meaning == CATALOGUE[expected].meaning


def test_catalogue_covers_every_mode() -> None:
    assert set(CATALOGUE) == set(MODES)
    assert CATALOGUE["UC"].restart_helps == "sometimes"
    assert all(CATALOGUE[m].restart_helps == "no" for m in ("UO", "UH", "UT", "URX", "RL", "NONE"))


# ---- many calls -> one signature ------------------------------------------------------------------------


def test_flag_wins_and_unflagged_errors_are_propagated() -> None:
    sig = failure_signature(
        [
            obs("SPN-1", 503, "UO"),
            obs("SPN-2", 503, "UO"),
            obs("SPN-3", 503, None, reporter="destination", service="gateway-edge"),
            obs("SPN-4", 200, None, reporter="destination", service="ledger-service"),
        ]
    )
    assert sig.mode.code == "UO" and sig.basis == "flags"
    assert sig.supporting == ["SPN-1", "SPN-2"]
    assert sig.propagated == ["SPN-3"]
    assert sig.upstreams == ["ledger-service"]
    assert sig.by_mode == {"UO": 2, "no_flag": 1}


def test_genuine_upstream_error_needs_both_reporters() -> None:
    caller_only = failure_signature([obs("SPN-1", 503, "-")])
    assert caller_only.mode.code == "UNKNOWN" and caller_only.basis == "none"

    both = failure_signature(
        [obs("SPN-1", 503, "-"), obs("SPN-2", 503, "-", reporter="destination", service="ledger-service")]
    )
    assert both.mode.code == "NONE" and both.basis == "both_reporters"


def test_destination_error_on_another_service_is_not_genuine() -> None:
    sig = failure_signature(
        [obs("SPN-1", 503, "-"), obs("SPN-2", 503, None, reporter="destination", service="kyc-service")]
    )
    assert sig.mode.code == "UNKNOWN"  # exact upstream match only, never "some server failed"


def test_text_hint_fills_in_only_without_flags_and_disagreement_is_recorded() -> None:
    hinted = failure_signature([obs("LOG-1", 503, None)], text_hints={"LOG-1": "UO"})
    assert hinted.mode.code == "UO" and hinted.basis == "text_hint"

    flagged = failure_signature([obs("LOG-1", 503, "UO")], text_hints={"LOG-1": "UH"})
    assert flagged.mode.code == "UO"  # the structured flag wins
    assert flagged.disagreements == ["LOG-1: flag UO but log text suggests UH"]


def test_mixed_flags_pick_the_most_frequent_and_say_so() -> None:
    sig = failure_signature([obs("S1", 503, "UO"), obs("S2", 503, "UO"), obs("S3", 503, "UH")])
    assert sig.mode.code == "UO"
    assert any("more than one flag" in n for n in sig.notes)


def test_flag_at_an_unusual_reporter_is_noted() -> None:
    sig = failure_signature([obs("S1", 503, "UO", reporter="destination", service="ledger-service")])
    assert sig.mode.code == "UO"
    assert any("usually seen at the source" in n for n in sig.notes)


def test_no_failures_is_not_a_signature() -> None:
    sig = failure_signature([obs("S1", 200, "-")])
    assert sig.mode.code == "UNKNOWN" and sig.basis == "none"
    assert sig.notes == ["no failed call in the evidence"]


# ---- the fixtures, both readings (expected modes live only here) -----------------------------------------

EXPECTED = {
    "A": ("UO", []),
    "B": ("NONE", ["canary"]),
    "C": ("RL", []),
    "D": ("URX", []),
    "E": ("UC", []),
    "F": ("UO", []),
    "G": ("UO", []),
    "H": ("UH", []),
}


@pytest.mark.parametrize("reading", ["part1", "corrected"])
@pytest.mark.parametrize("scenario", sorted(EXPECTED))
def test_fixture_signatures(scenario: str, reading: str) -> None:
    bundle = CAT.load(scenario, reading)
    observations = [from_span(s) for s in bundle.spans] + [from_log(line) for line in bundle.logs]
    sig = failure_signature(observations)
    code, subsets = EXPECTED[scenario]
    assert sig.mode.code == code, sig
    for subset in subsets:
        assert subset in sig.subsets
    if code in ("UO", "UH", "URX", "NONE"):
        assert sig.upstreams == ["ledger-service"]
    assert sig.supporting  # every signature names the evidence it rests on


def test_e_names_the_crashing_pod() -> None:
    bundle = CAT.load("E", "corrected")
    sig = failure_signature([from_span(s) for s in bundle.spans] + [from_log(x) for x in bundle.logs])
    assert len(sig.pods) == 1 and sig.pods[0].endswith("x4k2p")
    assert sig.restart_helps == "sometimes"


def test_part1_logs_without_reporter_infer_the_caller_side() -> None:
    bundle = CAT.load("A", "part1")
    overflow = [from_log(x) for x in bundle.logs if x.attributes.get("upstream")]
    assert overflow and all(o.reporter == "source" and o.upstream == "ledger-service" for o in overflow)
    assert all(o.flag is None for o in overflow)  # Part I logs carry no flag: text goes through classify_logs
