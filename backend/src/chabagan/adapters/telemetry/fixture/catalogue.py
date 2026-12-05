"""The fixture catalogue: what can be replayed (`GET /scenarios`) and how to load it (`POST /runs`).

Reads the organiser `index.json` files; nothing about the scenarios is hard-coded here.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from chabagan.adapters.telemetry.fixture.advanced import read_advanced
from chabagan.adapters.telemetry.fixture.part1 import FixtureError, read_compact, read_json
from chabagan.domain.telemetry.run import FixtureBundle

READINGS = ("part1", "corrected", "advanced", "variant")


@dataclass(frozen=True)
class ScenarioEntry:
    scenario: str
    reading: str
    kind: str
    title: str
    file: str
    counts: dict[str, Any]
    requirements: list[str]


class FixtureCatalogue:
    def __init__(self, fixtures_dir: Path) -> None:
        self.root = Path(fixtures_dir)

    def _index(self, sub: str) -> dict[str, Any]:
        path = self.root / sub / "index.json" if sub else self.root / "index.json"
        return read_json(path) if path.exists() else {}

    def entries(self) -> list[ScenarioEntry]:
        out: list[ScenarioEntry] = []
        for sub, reading in (("", "part1"), ("corrected", "corrected")):
            for s in self._index(sub).get("scenarios", []):
                out.append(
                    ScenarioEntry(
                        scenario=str(s["id"]),
                        reading=reading,
                        kind=reading,
                        title=str(s.get("title", "")),
                        file=str(Path(sub) / s["file"]) if sub else str(s["file"]),
                        counts=dict(s.get("counts", {})),
                        requirements=list(s.get("requirements", [])),
                    )
                )
        adv = self._index("advanced")
        for s in adv.get("scenarios", []):
            out.append(
                ScenarioEntry(
                    str(s["id"]),
                    "advanced",
                    "advanced",
                    str(s.get("title", "")),
                    str(Path("advanced") / s["file"]),
                    dict(s.get("counts", {})),
                    list(s.get("requirements", [])),
                )
            )
        for s in adv.get("variants", []):
            req = s.get("requirement")
            out.append(
                ScenarioEntry(
                    str(s["id"]),
                    "variant",
                    "variant",
                    str(s.get("title", "")),
                    str(Path("advanced") / s["file"]),
                    dict(s.get("counts", {})),
                    [req] if req else [],
                )
            )
        return out

    def find(self, scenario: str, reading: str) -> ScenarioEntry:
        for e in self.entries():
            if e.scenario == scenario and e.reading == reading:
                return e
        known = sorted({f"{e.scenario}/{e.reading}" for e in self.entries()})
        raise FixtureError(
            f"unknown scenario {scenario!r} with reading {reading!r}; known: {', '.join(known)}"
        )

    def seed(self, reading: str) -> int | None:
        sub = {"part1": "", "corrected": "corrected"}.get(reading, "advanced")
        value = self._index(sub).get("seed")
        return int(value) if value is not None else None

    def load(self, scenario: str, reading: str, dataset: str = "bundled") -> FixtureBundle:
        if dataset != "bundled":  # other datasets are read through adapters/telemetry/fixture/datasets.py
            raise FixtureError(f"unknown dataset {dataset!r}")
        entry = self.find(scenario, reading)
        path = self.root / entry.file
        seed = self.seed(reading)
        if reading in ("part1", "corrected"):
            return read_compact(path, kind=entry.kind, reading=reading, seed=seed)
        return read_advanced(path, kind=entry.kind, reading=reading, seed=seed)
