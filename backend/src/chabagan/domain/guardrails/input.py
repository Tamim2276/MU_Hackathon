"""Input layer: untrusted text (logs, commit messages, PR text, span attributes) is wrapped and scanned.

Text that matches an injection pattern is flagged and recorded. It is still evidence, never an instruction:
no tool exists that could resolve an incident or skip approval, whatever the text says (defence in depth).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from chabagan.domain.guardrails.model import FLAG, GuardrailDecision, InjectionFlag

EXCERPT_CHARS = 240


class InputGuard:
    def __init__(self, patterns: Sequence[str]) -> None:
        self._patterns = [(p, re.compile(p, re.IGNORECASE)) for p in patterns]

    @staticmethod
    def wrap(source: str, text: str) -> str:
        """Mark text as data for any prompt. A closing tag inside the text cannot end the wrapper."""
        safe_source = re.sub(r"[^A-Za-z0-9_.:/-]", "_", source)
        body = text.replace("</untrusted", "&lt;/untrusted")
        return f'<untrusted source="{safe_source}">{body}</untrusted>'

    def matches(self, text: str) -> list[str]:
        return [p for p, rx in self._patterns if rx.search(text or "")]

    def scan(self, items: Iterable[tuple[str, str, str]]) -> list[InjectionFlag]:
        """items: (source_kind, source_ref, text). One flag per item that matches any pattern."""
        flags: list[InjectionFlag] = []
        for kind, ref, text in items:
            hit = self.matches(text)
            if hit:
                excerpt = " ".join((text or "").split())[:EXCERPT_CHARS]
                flags.append(InjectionFlag(kind, ref, excerpt, tuple(hit)))
        return flags

    @staticmethod
    def decision(flag: InjectionFlag) -> GuardrailDecision:
        return GuardrailDecision(
            "input",
            "injection_pattern",
            FLAG,
            f"{flag.source_kind} {flag.source_ref} matches {', '.join(flag.patterns)}; "
            "used only as evidence text",
        )
