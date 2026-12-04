"""Evidence query text (Y5 S6): the `EvidenceItem.query` strings, parsed so `GET /query` can re-run them.

Grammar (one line):  [sum(increase(]NAME{k="v",...}[))] [ [from .. to] ] [ | k="v" ]
NAME `logs` -> log lines, `spans` -> trace spans, `changes` -> change events, anything else -> a metric name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from chabagan.domain.shared.errors import ValidationFailed

LANGS = {"promql": "metric", "logql": "log", "traceql": "span", "sql": "change"}
_KINDS = {"logs": "log", "spans": "span", "changes": "change"}
_QUERY = re.compile(
    r"^\s*(?:sum\(increase\()?(?P<name>[A-Za-z_:][\w:]*)\{(?P<sel>[^}]*)\}\)*\s*"
    r"(?:\[(?P<win>[^\]]*)\])?\s*(?:\|\s*(?P<pipe>.*))?$"
)
_PAIR = re.compile(r'([A-Za-z_][\w.]*)\s*=\s*"([^"]*)"')


@dataclass(frozen=True)
class EvidenceQuery:
    kind: str  # "metric" | "log" | "span" | "change"
    name: str | None  # metric name; None for logs / spans / changes
    selectors: dict[str, str]
    filters: dict[str, str] = field(default_factory=dict)  # after the pipe
    start: datetime | None = None
    end: datetime | None = None
    text: str = ""


def _pairs(text: str | None) -> dict[str, str]:
    return dict(_PAIR.findall(text or ""))


def parse(text: str, lang: str | None = None) -> EvidenceQuery:
    m = _QUERY.match(text or "")
    if not m:
        raise ValidationFailed("q", 'not an evidence query: expected NAME{k="v",...} [| k="v"]')
    name = m.group("name")
    kind = _KINDS.get(name, "metric")
    if lang is not None:
        if lang not in LANGS:
            raise ValidationFailed("lang", f"unknown query language '{lang}'; use one of {', '.join(LANGS)}")
        if LANGS[lang] != kind:
            raise ValidationFailed(
                "lang", f"'{lang}' queries {LANGS[lang]} data, this query reads {kind} data"
            )
    start = end = None
    if m.group("win"):
        parts = [p.strip() for p in m.group("win").split("..")]
        if len(parts) != 2:
            raise ValidationFailed("q", "window must be [from .. to]")
        try:
            start, end = (datetime.fromisoformat(p) for p in parts)
        except ValueError as err:
            raise ValidationFailed("q", f"window times must be ISO-8601: {err}") from err
    return EvidenceQuery(
        kind=kind,
        name=name if kind == "metric" else None,
        selectors=_pairs(m.group("sel")),
        filters=_pairs(m.group("pipe")),
        start=start,
        end=end,
        text=text.strip(),
    )
