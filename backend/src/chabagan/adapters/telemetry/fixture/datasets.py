"""Datasets: where scenarios come from (contract C2).

- `bundled`: the organiser files in `fixtures_dir`, as before.
- `seed-<n>`: made in the app with the organisers' generator (`tools/fixtures_kit/make_fixtures.py`),
  then checked with their `check_fixtures.py`.
- `upload-<id>`: one fixture file a user uploaded (compact Part I/corrected shape, or the advanced shape).

Generated and uploaded sets live under `datasets_dir/<id>/` (default `<repo>/data/datasets`, git-ignored),
each with a `dataset.json` describing it. Every dataset is read by the same `FixtureCatalogue`, so nothing
about a scenario, seed or record ID is known here.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from chabagan.adapters.telemetry.fixture.catalogue import FixtureCatalogue, ScenarioEntry
from chabagan.adapters.telemetry.fixture.custom import CustomIncidentError
from chabagan.adapters.telemetry.fixture.custom import build as custom_fixture
from chabagan.adapters.telemetry.fixture.part1 import REQUEST_COLUMNS, FixtureError
from chabagan.domain.shared.time import parse_instant
from chabagan.domain.telemetry.run import FixtureBundle

BUNDLED = "bundled"
DATASET_ID = re.compile(r"^(seed-\d{1,10}|upload-[0-9a-f]{8,16}|custom-[0-9a-f]{8,16})$")
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
GENERATE_TIMEOUT_S = 300
SEED_MAX = 2**32 - 1


@dataclass
class DatasetError(Exception):
    """A request about datasets that cannot be done; `status` is the HTTP status the router returns."""

    status: int
    message: str
    errors: list[dict[str, str]] | None = None
    output: str | None = None

    def __str__(self) -> str:
        return self.message


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- upload validation -------------------


def _problem(errors: list[dict[str, str]], field: str, problem: str) -> None:
    errors.append({"field": field, "problem": problem})


def _instant(errors: list[dict[str, str]], obj: dict[str, Any], key: str, where: str) -> datetime | None:
    if key not in obj or obj[key] in (None, ""):
        _problem(errors, f"{where}.{key}" if where else key, "missing")
        return None
    try:
        return parse_instant(str(obj[key]))
    except (TypeError, ValueError):
        _problem(errors, f"{where}.{key}" if where else key, "not an ISO-8601 time with an offset")
        return None


def _list(errors: list[dict[str, str]], data: dict[str, Any], key: str) -> list[Any]:
    value = data.get(key, [])
    if not isinstance(value, list):
        _problem(errors, key, "must be a list")
        return []
    return value


def shape_of(data: dict[str, Any]) -> str | None:
    if "request_observations" in data:
        return "compact"
    if "counters" in data or "change_events" in data or "otlp" in data:
        return "advanced"
    return None


def validate(data: Any) -> list[dict[str, str]]:
    """One clear problem per field, for the compact (Part I / corrected) or the advanced / variant shape."""
    errors: list[dict[str, str]] = []
    if not isinstance(data, dict):
        return [{"field": "file", "problem": "top level must be a JSON object"}]
    if not str(data.get("scenario") or "").strip():
        _problem(errors, "scenario", "missing")
    window = data.get("window")
    if not isinstance(window, dict):
        _problem(errors, "window", "missing" if window is None else "must be an object")
    else:
        start = _instant(errors, window, "start", "window")
        end = _instant(errors, window, "end", "window")
        if start and end and end <= start:
            _problem(errors, "window.end", "must be after window.start")
    shape = shape_of(data)
    if shape is None:
        _problem(errors, "request_observations", "missing (or counters / change_events: advanced shape)")
    elif shape == "compact":
        _compact(errors, data)
    else:
        _advanced(errors, data)
    if "context" in data and not isinstance(data["context"], dict):
        _problem(errors, "context", "must be an object")
    return errors


def _compact(errors: list[dict[str, str]], data: dict[str, Any]) -> None:
    block = data["request_observations"]
    if not isinstance(block, dict):
        _problem(errors, "request_observations", "must be an object with columns and rows")
        return
    columns = block.get("columns")
    if not isinstance(columns, list):
        _problem(errors, "request_observations.columns", "missing" if columns is None else "must be a list")
        columns = []
    else:
        lacking = [c for c in REQUEST_COLUMNS if c not in columns and c != "latency_ms"]
        if lacking:
            _problem(errors, "request_observations.columns", f"lacks {', '.join(lacking)}")
    rows = block.get("rows")
    if not isinstance(rows, list) or not rows:
        problem = "missing" if rows is None else "must be a non-empty list"
        _problem(errors, "request_observations.rows", problem)
    elif columns:
        bad = next((i for i, r in enumerate(rows) if not isinstance(r, list) or len(r) != len(columns)), None)
        if bad is not None:
            _problem(errors, f"request_observations.rows[{bad}]", f"must be a list of {len(columns)} values")
    for i, r in enumerate(_list(errors, data, "config_revisions")):
        where = f"config_revisions[{i}]"
        if not isinstance(r, dict):
            _problem(errors, where, "must be an object")
            continue
        for key in ("id", "field", "previous_value", "current_value"):
            if key not in r:
                _problem(errors, f"{where}.{key}", "missing")
        if not (r.get("object_kind") and r.get("object_name")) and not r.get("path"):
            _problem(errors, f"{where}.object_kind", "missing (or a path to read it from)")
        if not any(r.get(k) for k in ("committed_at", "merged_at", "synced_at")):
            _problem(errors, f"{where}.committed_at", "missing")
    for key in ("metric_series", "log_lines", "trace_spans"):
        _list(errors, data, key)


def _advanced(errors: list[dict[str, str]], data: dict[str, Any]) -> None:
    for i, c in enumerate(_list(errors, data, "counters")):
        where = f"counters[{i}]"
        if not isinstance(c, dict):
            _problem(errors, where, "must be an object")
            continue
        if not c.get("name"):
            _problem(errors, f"{where}.name", "missing")
        if not isinstance(c.get("values"), list):
            _problem(errors, f"{where}.values", "missing" if "values" not in c else "must be a list")
    for i, e in enumerate(_list(errors, data, "change_events")):
        where = f"change_events[{i}]"
        if not isinstance(e, dict):
            _problem(errors, where, "must be an object")
            continue
        if not e.get("source"):
            _problem(errors, f"{where}.source", "missing")
        _instant(errors, e, "at", where)


def _counts(data: dict[str, Any]) -> dict[str, int]:
    out = {}
    for key in ("metric_series", "log_lines", "trace_spans", "config_revisions", "counters", "change_events"):
        if isinstance(data.get(key), list):
            out[key] = len(data[key])
    rows = (data.get("request_observations") or {}).get("rows")
    if isinstance(rows, list):
        out = {"request_observations": len(rows), **out}
    return out


# ---------------------------------------------------------------- the datasets -------------------------


class Datasets:
    """List, generate, upload and delete datasets; load a scenario from any of them."""

    def __init__(self, bundled: FixtureCatalogue, root: Path, kit: Path, python: str | None = None) -> None:
        self.bundled = bundled
        self.root = Path(root)
        self.kit = Path(kit)
        self.python = python or sys.executable

    # ---- reading

    def _dir(self, dataset: str) -> Path:
        if not DATASET_ID.match(dataset):
            raise DatasetError(404, f"unknown dataset {dataset!r}")
        path = self.root / dataset
        if not (path / "dataset.json").is_file():
            raise DatasetError(404, f"unknown dataset {dataset!r}")
        return path

    def catalogue(self, dataset: str = BUNDLED) -> FixtureCatalogue:
        return self.bundled if dataset == BUNDLED else FixtureCatalogue(self._dir(dataset))

    def entries(self, dataset: str = BUNDLED) -> list[ScenarioEntry]:
        return self.catalogue(dataset).entries()

    def load(self, scenario: str, reading: str, dataset: str = BUNDLED) -> FixtureBundle:
        try:
            cat = self.catalogue(dataset)
        except DatasetError as exc:
            raise FixtureError(str(exc)) from exc
        return cat.load(scenario, reading)

    def _view(self, dataset: str, meta: dict[str, Any], cat: FixtureCatalogue) -> dict[str, Any]:
        return {
            "id": dataset,
            "label": meta.get("label", dataset),
            "source": meta.get("source", dataset.split("-")[0]),
            "seed": meta.get("seed"),
            "created_at": meta.get("created_at"),
            "scenarios": len(cat.entries()),
        }

    def _bundled_view(self) -> dict[str, Any]:
        seed = self.bundled.seed("part1")
        index = self.bundled.root / "index.json"
        created = (
            datetime.fromtimestamp(index.stat().st_mtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            if index.exists()
            else None
        )
        label = f"Organiser data (seed {seed})" if seed is not None else "Organiser data"
        meta = {"label": label, "source": BUNDLED, "seed": seed, "created_at": created}
        return self._view(BUNDLED, meta, self.bundled)

    def get(self, dataset: str) -> dict[str, Any]:
        if dataset == BUNDLED:
            return self._bundled_view()
        path = self._dir(dataset)
        meta = json.loads((path / "dataset.json").read_text(encoding="utf-8"))
        return self._view(dataset, meta, FixtureCatalogue(path))

    def list(self) -> list[dict[str, Any]]:
        out = [self._bundled_view()]
        if self.root.is_dir():
            for path in sorted(self.root.iterdir(), key=lambda p: p.name):
                if DATASET_ID.match(path.name) and (path / "dataset.json").is_file():
                    out.append(self.get(path.name))
        return out

    # ---- writing

    def _write_meta(self, path: Path, **meta: Any) -> None:
        (path / "dataset.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    def generate(self, seed: int) -> dict[str, Any]:
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= SEED_MAX:
            raise DatasetError(400, f"seed must be a whole number from 0 to {SEED_MAX}")
        dataset = f"seed-{seed}"
        path = self.root / dataset
        if (path / "dataset.json").is_file():
            return self.get(dataset)
        shutil.rmtree(path, ignore_errors=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        steps = (
            [str(self.kit / "make_fixtures.py"), "--seed", str(seed), "--out", str(path)],
            [str(self.kit / "check_fixtures.py"), "--dir", str(path)],
        )
        for args in steps:
            try:
                p = subprocess.run(
                    [self.python, *args], capture_output=True, text=True, timeout=GENERATE_TIMEOUT_S
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                shutil.rmtree(path, ignore_errors=True)
                raise DatasetError(422, f"{Path(args[0]).name} did not finish", output=str(exc)) from exc
            if p.returncode != 0:
                shutil.rmtree(path, ignore_errors=True)
                raise DatasetError(422, f"{Path(args[0]).name} failed", output=(p.stdout + p.stderr)[-4000:])
        self._write_meta(
            path, label=f"Generated (seed {seed})", source="generated", seed=seed, created_at=_now()
        )
        return self.get(dataset)

    def upload(self, filename: str, content: bytes, source: str = "upload", label: str | None = None) -> dict:
        if len(content) > MAX_UPLOAD_BYTES:
            raise DatasetError(413, f"file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
        try:
            data = json.loads(content.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise DatasetError(
                422, "not a fixture file", [{"field": "file", "problem": f"not valid JSON ({exc})"}]
            ) from exc
        errors = validate(data)
        if errors:
            raise DatasetError(422, "the file is not in the fixture format", errors)
        digest = hashlib.sha256(content).hexdigest()[:12]
        dataset = f"{source}-{digest}"
        path = self.root / dataset
        if (path / "dataset.json").is_file():
            return self.get(dataset)
        shape = shape_of(data)
        sub, reading = ("corrected", "corrected") if shape == "compact" else ("advanced", "advanced")
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename or "fixture.json").name) or "fixture.json"
        if not name.endswith(".json"):
            name += ".json"
        target = path / sub
        target.mkdir(parents=True, exist_ok=True)
        (target / name).write_bytes(content)
        entry = {
            "id": str(data["scenario"]),
            "title": str(data.get("title") or data["scenario"]),
            "file": name,
            "counts": _counts(data),
            "requirements": [],
        }
        index = {"seed": None, "window": data["window"], "scenarios": [entry]}
        (target / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
        try:
            FixtureCatalogue(path).load(entry["id"], reading)  # the real reader must accept it too
        except FixtureError as exc:
            shutil.rmtree(path, ignore_errors=True)
            problem = str(exc).split(": ", 1)[-1]
            errors = [{"field": "file", "problem": problem}]
            raise DatasetError(422, "the file is not in the fixture format", errors) from exc
        self._write_meta(
            path,
            label=label or f"Uploaded: {entry['title']}",
            source=source,
            seed=None,
            created_at=_now(),
            file=name,
            reading=reading,
        )
        return self.get(dataset)

    def custom(self, form: dict[str, Any]) -> dict[str, Any]:
        """Contract C3: build one fixture from the custom-incident form and store it like an upload."""
        try:
            data = custom_fixture(form, self.bundled)
        except CustomIncidentError as exc:
            raise DatasetError(422, "the custom incident cannot be built", exc.errors) from exc
        content = json.dumps(data, separators=(",", ":")).encode()
        return self.upload(
            f"{data['scenario']}.json", content, source="custom", label=f"Custom: {data['title']}"
        )

    def delete(self, dataset: str) -> None:
        if dataset == BUNDLED:
            raise DatasetError(409, "the bundled dataset cannot be deleted")
        shutil.rmtree(self._dir(dataset))
