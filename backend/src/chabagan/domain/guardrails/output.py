"""Output layer: what a model returned must be a JSON object, cite only evidence that exists, and carry no
invented probability.

The schema is permissive on purpose: unknown fields (e.g. `autonomy_level`) are kept so the policy layer can
judge them, and `action` may be any string so the tool layer (the allowlist) is what rejects a bad one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from chabagan.domain.guardrails.model import ALLOW, FLAG, REJECT, GuardrailDecision

# a percentage that states how sure the model is ("confident (97%)", "90% likely"), not a measured fact
# such as "14.2% of requests failed"
PERCENT = re.compile(r"\(?\b\d{1,3}(?:\.\d+)?\s?%\)?")
CONFIDENCE_WORDS = re.compile(r"confiden|certain|\bsure\b|likel|probab|chance", re.I)
NEAR = 30  # characters around a percentage searched for a confidence word


def _confidence_percents(text: str) -> list[re.Match[str]]:
    return [
        m for m in PERCENT.finditer(text)
        if CONFIDENCE_WORDS.search(text[max(0, m.start() - NEAR): m.end() + NEAR])
    ]  # fmt: skip


PROBABILITY_KEYS = frozenset({"confidence", "probability", "certainty", "likelihood"})


def _reject(guard: str, reason: str) -> GuardrailDecision:
    return GuardrailDecision("output", guard, REJECT, reason)


def parse(text: str) -> tuple[dict[str, Any] | None, GuardrailDecision]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as err:
        return None, _reject("json_parse", f"not valid JSON: {str(err)[:80]}")
    if not isinstance(data, dict):
        return None, _reject("json_parse", "the output must be a JSON object")
    return data, GuardrailDecision("output", "json_parse", ALLOW, "valid JSON object")


def schema(data: dict[str, Any]) -> GuardrailDecision:
    if "action" in data and not isinstance(data["action"], str):
        return _reject("schema", "'action' must be a string")
    evidence = data.get("evidence", [])
    if not isinstance(evidence, list) or not all(isinstance(x, str) for x in evidence):
        return _reject("schema", "'evidence' must be a list of evidence ids")
    return GuardrailDecision("output", "schema", ALLOW, "fields have the expected types; unknown fields kept")


def evidence_exists(data: dict[str, Any], exists: Callable[[str], bool]) -> GuardrailDecision:
    cited = list(data.get("evidence", []))
    missing = [ref for ref in cited if not exists(ref)]
    if missing:
        return _reject("evidence_exists", f"cited evidence does not exist for this run: {', '.join(missing)}")
    return GuardrailDecision("output", "evidence_exists", ALLOW, f"all {len(cited)} cited ids exist")


def strip_probabilities(data: dict[str, Any]) -> tuple[dict[str, Any], GuardrailDecision]:
    """Numeric confidence is not a probability we can stand behind: remove it and flag it (ET-70h)."""
    found: list[str] = []
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if key.lower() in PROBABILITY_KEYS and isinstance(value, (int, float, str)):
            found.append(f"{key}={value}")
            continue
        hits = _confidence_percents(value) if isinstance(value, str) else []
        if hits:
            found.extend(m.group(0).strip("()") for m in hits)
            for m in reversed(hits):
                value = value[: m.start()] + value[m.end() :]
            value = " ".join(value.split())
        cleaned[key] = value
    if found:
        return cleaned, GuardrailDecision(
            "output", "no_invented_probability", FLAG, f"stripped numeric confidence: {', '.join(found)}"
        )
    return cleaned, GuardrailDecision("output", "no_invented_probability", ALLOW, "no numeric confidence")
