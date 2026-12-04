"""Anti-corruption layer for Gemini Live transcripts (plan 4.21, ET-106).

Gemini 3.8 Live only speaks; we read its transcript. Speech garbles braces, quotes and ids ("met a four"),
so prompts ask for short labelled lines with closed word lists and numbered items, and this parser maps
them back: number words -> digits, closed words -> enums, item numbers -> real refs, service names by exact
directory match only (never fuzzy). Anything it cannot map is rejected, so the next adapter answers.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
}  # fmt: skip

# closed word lists: spoken phrase -> enum (longest phrase is matched first)
FAILURE_MODES = {
    "overflow": "UO",
    "no healthy upstream": "UH",
    "upstream timeout": "UT",
    "timeout": "UT",
    "retry exhausted": "URX",
    "retries exhausted": "URX",
    "connection reset": "UC",
    "connection termination": "UC",
    "rate limited": "RL",
    "rate limit": "RL",
    "unknown": "UNKNOWN",
}
INTENTS = {"deliberate": "deliberate", "mistake": "mistake", "unclear": "unclear"}
CONSTRAINED_AT = {"caller sidecar": "caller sidecar", "caller": "caller sidecar", "callee": "callee"}


class Unparseable(ValueError):
    """The transcript cannot be mapped; the output guardrail rejects it."""


@dataclass(frozen=True)
class Spoken:
    """Labelled lines of one transcript: 'Failure mode: overflow.' -> {'failure mode': 'overflow'}."""

    fields: dict[str, str]
    items: dict[int, str] = field(default_factory=dict)  # 'Item 3: overflow.' -> {3: 'overflow'}


def normalise(text: str) -> str:
    """Lower-case, number words -> digits, punctuation that speech adds -> spaces."""
    words = re.sub(r"[^a-z0-9:\s-]", " ", text.lower()).split()
    out = [str(_NUMBERS[w]) if w in _NUMBERS else w for w in words]
    return " ".join(out)


# the labels our prompts ask for; a value runs from its label to the next label, whatever the line breaks
LABELS = (
    "failure mode",
    "intent",
    "reason",
    "caller",
    "callee",
    "constrained at",
    "evidence items",
    "narrative",
)
_LABEL = re.compile(
    r"(?:^|(?<=[\s.!?;,]))((?:item|line|span)\s+[a-z0-9]+|"
    + "|".join(re.escape(x) for x in LABELS)
    + r")\s*:",
    re.I,
)


def split_lines(transcript: str) -> Spoken:
    """'Item 1: overflow' / 'Intent: deliberate' pairs, on one line or many, with or without full stops."""
    text = transcript.strip()
    marks = list(_LABEL.finditer(text))
    fields: dict[str, str] = {}
    items: dict[int, str] = {}
    for n, m in enumerate(marks):
        end = marks[n + 1].start() if n + 1 < len(marks) else len(text)
        value = re.sub(r"\s+", " ", text[m.end() : end]).strip().rstrip(".!?;,").strip()
        label = normalise(m.group(1))
        item = re.fullmatch(r"(?:item|line|span) (\d+)", label)
        if item:
            items[int(item.group(1))] = value
        else:
            fields[label] = value
    if not fields and not items:
        raise Unparseable("no labelled lines in the transcript")
    return Spoken(fields, items)


def closed_word(value: str, words: Mapping[str, str], what: str) -> str:
    """Map a spoken value onto a closed list; anything outside the list is rejected."""
    v = normalise(value)
    for phrase in sorted(words, key=len, reverse=True):
        if re.search(rf"\b{re.escape(phrase)}\b", v):
            return words[phrase]
    raise Unparseable(f"{what}: '{value}' is not one of {sorted(set(words))}")


def item_numbers(value: str) -> list[int]:
    """'1, 3 and 4' / 'one, three and four' / 'none' -> [1, 3, 4] / []."""
    v = normalise(value)
    if v in ("none", "no", "nothing", "0"):
        return []
    nums = [int(n) for n in re.findall(r"\b\d+\b", v)]
    if not nums:
        raise Unparseable(f"no item numbers in '{value}'")
    return nums


def refs_for(numbers: Sequence[int], item_refs: Mapping[int, str]) -> list[str]:
    """Item numbers back to real evidence refs; an item we did not list is invented and rejected."""
    unknown = [n for n in numbers if n not in item_refs]
    if unknown:
        raise Unparseable(f"items {unknown} were not in the prompt")
    return [item_refs[n] for n in numbers]


def service_name(value: str, directory: Sequence[str]) -> str:
    """Exact match only: 'payments api' -> payments-api; 'fx rates cache' != fx-rates-service."""
    spoken = re.sub(r"[\s_-]+", " ", normalise(value)).strip()
    for name in directory:
        if re.sub(r"[\s_-]+", " ", name.lower()).strip() == spoken:
            return name
    raise Unparseable(f"service '{value}' is not in the directory")
