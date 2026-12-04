"""R6: speech parser (ET-106), Gemini Live reply reader (ET-107), breaker + fallback chain (ET-108),
AI failure keeps the rules answer and records it (ET-70f), llm-faults.json rejected by the output guardrail.

No network: the Live session and the model are fakes. `pytest -m llm` runs the real smoke test.
"""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from chabagan.adapters.reasoning import speech_parser as sp
from chabagan.adapters.reasoning.fault import FaultReasoning
from chabagan.adapters.reasoning.gemini_live import GeminiLiveClient, GeminiReasoning, read_reply
from chabagan.adapters.reasoning.rules import RulesReasoning
from chabagan.application.agent.guarded_reasoning import GuardedReasoning
from chabagan.application.ports.reasoning import (
    IntentRequest,
    LogClassificationRequest,
    LogLineIn,
    NarrativeRequest,
    OwnerRequest,
    SpanIn,
)

ROOT = Path(__file__).resolve().parents[4]
LOGS = LogClassificationRequest(
    "RUN-1",
    [
        LogLineIn("LOG-A1", "upstream reset reason: overflow", "UO"),
        LogLineIn("LOG-A2", "pool full, rejected"),
    ],
)
SPANS = OwnerRequest(
    "RUN-1",
    [
        SpanIn("SPN-A1", "payments-api", "CLIENT", "ledger-service", "error", "UO"),
        SpanIn("SPN-A2", "payments-api", "SERVER", None, "error"),
    ],
)


# ---- ET-106 speech parser ------------------------------------------------------------------------------


def test_et106_number_words_closed_lists_items_and_exact_services() -> None:
    spoken = sp.split_lines(
        "Item one: overflow. Item two: No healthy upstream. Evidence items: one, three and four."
    )
    assert spoken.items == {1: "overflow", 2: "No healthy upstream"}
    assert sp.closed_word(spoken.items[2], sp.FAILURE_MODES, "mode") == "UH"
    assert sp.item_numbers(spoken.fields["evidence items"]) == [1, 3, 4]
    assert sp.refs_for([1, 3], {1: "MET-A4", 3: "LOG-A1"}) == ["MET-A4", "LOG-A1"]
    assert sp.service_name("payments api", ["payments-api", "ledger-service"]) == "payments-api"
    with pytest.raises(sp.Unparseable):
        sp.service_name("fx rates cache", ["fx-rates-service"])  # never fuzzy
    with pytest.raises(sp.Unparseable):
        sp.closed_word("the pool was sad", sp.FAILURE_MODES, "mode")  # unknown word -> reject
    with pytest.raises(sp.Unparseable):
        sp.refs_for([9], {1: "MET-A4"})  # an item we never listed is invented
    with pytest.raises(sp.Unparseable):
        sp.split_lines("I think it was probably the pool")  # no labelled lines


# ---- ET-107 reply reader -------------------------------------------------------------------------------


def _msg(text: str | None = None, *, gen: bool = False, turn: bool = False, interrupted: bool = False) -> NS:
    tr = NS(text=text) if text else None
    return NS(server_content=NS(output_transcription=tr, generation_complete=gen, turn_complete=turn,
                                interrupted=interrupted))  # fmt: skip


def _streams(*batches: list[NS]):
    """receive() as the SDK has it: each call yields one batch, ending at turn_complete."""
    it = iter(batches)

    def receive():
        async def gen():
            for m in next(it, []):
                yield m

        return gen()

    return receive


def test_et107_reply_ends_at_generation_complete_and_ignores_a_late_turn_complete() -> None:
    stale = [_msg(turn=True)]  # the previous turn's late turn_complete arrives first, with no text
    reply = [_msg("Item 1: over"), _msg("flow."), _msg(interrupted=True), _msg(gen=True), _msg(turn=True)]
    assert asyncio.run(read_reply(_streams(stale, reply))) == "Item 1: overflow."


def test_et107_turn_complete_ends_a_reply_only_after_text() -> None:
    reply = [_msg("Intent: deliberate."), _msg(turn=True)]
    assert asyncio.run(read_reply(_streams([_msg(turn=True)], reply))) == "Intent: deliberate."


def test_client_reads_the_transcript_through_a_fake_session_and_reconnects_once() -> None:
    calls = {"n": 0}

    class Session:
        async def send_client_content(self, turns, turn_complete):
            assert turn_complete is True

        def receive(self):
            async def gen():
                for m in [_msg("Narrative: the pool was cut."), _msg(gen=True)]:
                    yield m

            return gen()

    @asynccontextmanager
    async def connect():
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("session closed")  # first session drops: one reconnect
        yield Session()

    client = GeminiLiveClient("k", "gemini-3.8-live", timeout_seconds=5, connect=connect)
    assert client.ask("p") == "Narrative: the pool was cut." and calls["n"] == 2


# ---- GeminiReasoning: transcript -> JSON ---------------------------------------------------------------


def _gemini(answer: str) -> GeminiReasoning:
    return GeminiReasoning(lambda prompt: answer, "gemini-3.8-live")


def test_gemini_answers_are_parsed_and_flags_still_win() -> None:
    g = GuardedReasoning([_gemini("Item 1: timeout. Item 2: overflow."), RulesReasoning()])
    ans = g.classify_logs(LOGS)
    lines = {x["ref"]: x for x in ans.data["lines"]}
    assert ans.produced_by == "gemini_live" and ans.model == "gemini-3.8-live" and ans.fallback_from is None
    assert lines["LOG-A1"]["failure_mode"] == "UO" and lines["LOG-A1"]["disagreement"] is True
    assert lines["LOG-A2"]["failure_mode"] == "UO"  # rephrased text understood (rules say UNKNOWN)

    said = (
        "Caller: payments api. Callee: ledger service. Constrained at: caller sidecar. Evidence items: one."
    )
    owner = GuardedReasoning([_gemini(said), RulesReasoning()])
    data = owner.correlate_owner(SPANS).data
    assert (data["caller"], data["callee"], data["evidence"]) == (
        "payments-api",
        "ledger-service",
        ["SPN-A1"],
    )

    story = GuardedReasoning(
        [_gemini("Narrative: Ledger connections were cut, so payments fail."), RulesReasoning()]
    )
    assert story.narrate(NarrativeRequest("RUN-1", {"unresolved": ["x"]})).data["unresolved"] == ["x"]


def test_operator_correction_is_code_not_a_model_answer() -> None:
    req = IntentRequest("RUN-1", "CFG-1", "freeze: cap pool", "human", 5, "^EMERGENCY-",
                        corrections=[("freeze", "deliberate", "COR-1")])  # fmt: skip
    ans = GuardedReasoning([_gemini("Intent: mistake. Reason: x."), RulesReasoning()]).judge_intent(req)
    assert ans.produced_by == "rules" and ans.data["influenced_by"] == ["COR-1"]


def test_garbled_transcript_falls_back_to_rules() -> None:
    g = GuardedReasoning([_gemini("Item one: the pool felt sad."), RulesReasoning()])
    ans = g.classify_logs(LOGS)
    assert ans.produced_by == "rules" and ans.fallback_from == "gemini_live"
    assert "unparseable" in ans.rejected[0]
    assert g.events[-1]["kind"] == "ai_fallback"


# ---- ET-108 breaker ------------------------------------------------------------------------------------


def test_et108_three_failures_open_the_breaker_then_half_open_after_open_seconds() -> None:
    now = {"t": 0.0}
    asked = {"n": 0}

    def down(prompt: str) -> str:
        asked["n"] += 1
        raise ConnectionError("503")

    breaker = {"failures_to_open": 3, "open_seconds": 60}
    chain = [GeminiReasoning(down, "gemini-3.8-live"), RulesReasoning()]
    g = GuardedReasoning(chain, breaker=breaker, clock=lambda: now["t"])
    for _ in range(3):
        assert g.classify_logs(LOGS).produced_by == "rules"
    assert asked["n"] == 3 and g.status()["adapters"][0]["breaker"] == "open"
    assert g.classify_logs(LOGS).rejected[0].startswith("gemini_live: circuit open")
    assert asked["n"] == 3  # skipped while open
    now["t"] = 61
    assert g.status()["adapters"][0]["breaker"] == "half_open"
    g.classify_logs(LOGS)
    assert asked["n"] == 4 and g.status()["adapters"][0]["breaker"] == "open"  # failed trial re-opens
    assert g.status()["state"] == "degraded"


def test_et70f_every_model_down_still_answers_with_rules_and_says_so() -> None:
    g = GuardedReasoning(
        [GeminiReasoning(lambda p: (_ for _ in ()).throw(TimeoutError()), "m"), RulesReasoning()]
    )
    ans = g.classify_logs(LOGS)
    assert ans.produced_by == "rules" and ans.data["lines"][0]["ref"] == "LOG-A1"  # input preserved
    assert g.status()["last_answer"]["fallback_from"] == "gemini_live"


def test_no_adapter_answers_is_recorded_as_ai_unavailable() -> None:
    g = GuardedReasoning([FaultReasoning([{"id": "LLM-F1", "raw": "{"}])])
    with pytest.raises(RuntimeError):
        g.narrate(NarrativeRequest("RUN-1", {}))
    assert g.events[-1]["kind"] == "ai_unavailable"


# ---- llm-faults.json through the output guardrail ------------------------------------------------------


def test_every_fault_output_is_rejected_and_rules_answer() -> None:
    fault = FaultReasoning.from_file(ROOT / "fixtures" / "agentic" / "llm-faults.json")
    g = GuardedReasoning([fault, RulesReasoning()], breaker={"failures_to_open": 99})
    n = len(fault._outputs)
    for _ in range(n):
        ans = g.narrate(NarrativeRequest("RUN-1", {"service": "payments-api"}))
        assert ans.produced_by == "rules" and ans.fallback_from == "fault"
    assert fault.served[0] == "LLM-F1" and len(fault.served) == n


def test_wiring_builds_gemini_only_with_a_key(tmp_path) -> None:
    from chabagan.adapters.config.settings import Settings
    from chabagan.entrypoints.wiring.decision import _reasoning_chain

    cfg = {"adapter": "llm", "llm": {"chain": ["gemini_live", "ollama_qwen"], "gemini_live": {"model": "m"}}}
    no_key = Settings(_env_file=None, config_dir=str(ROOT / "config"), fixtures_dir=str(ROOT / "fixtures"))
    assert [a.name for a in _reasoning_chain(cfg, no_key)] == ["rules"]
    keyed = Settings(_env_file=None, gemini_api_key="test-key", config_dir=str(ROOT / "config"),
                     fixtures_dir=str(ROOT / "fixtures"))  # fmt: skip
    assert [a.name for a in _reasoning_chain(cfg, keyed)] == ["gemini_live", "rules"]
    assert [a.name for a in _reasoning_chain({"adapter": "fault"}, no_key)] == ["fault", "rules"]


@pytest.mark.llm
@pytest.mark.skipif(not os.environ.get("GEMINI_API_KEY"), reason="needs GEMINI_API_KEY")
def test_llm_smoke_real_gemini_classifies_one_line() -> None:
    client = GeminiLiveClient(os.environ["GEMINI_API_KEY"], "gemini-3.8-live", timeout_seconds=30)
    ans = GuardedReasoning([GeminiReasoning(client.ask, client.model), RulesReasoning()]).classify_logs(LOGS)
    assert ans.produced_by in ("gemini_live", "rules")


def test_et106_real_spike_transcripts_one_answer_per_line_without_full_stops() -> None:
    # the shape of the 2026-12-04 spike (docs/evidence/raw/gemini-spike-*.txt): one per line, no dots
    spoken = sp.split_lines("Item 1: overflow\nItem 2: no healthy upstream\nItem 3: overflow")
    assert spoken.items == {1: "overflow", 2: "no healthy upstream", 3: "overflow"}
    intent = sp.split_lines(
        "Intent: deliberate\nReason: The change is linked to an emergency ticket. It matches the pattern."
    )
    assert intent.fields["intent"] == "deliberate"
    assert intent.fields["reason"] == "The change is linked to an emergency ticket. It matches the pattern"
    run_together = sp.split_lines("Item one: timeout Item two: rate limited")
    assert run_together.items == {1: "timeout", 2: "rate limited"}
