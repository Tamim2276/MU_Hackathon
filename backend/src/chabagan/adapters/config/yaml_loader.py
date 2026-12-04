"""Load and validate config/*.yaml (anti-corruption layer for configuration).

YAML is parsed here, validated with Pydantic at the boundary, and converted into the
framework-free domain dataclasses in `chabagan.domain.slo.config`. Every problem is
reported with the dotted path of the offending field, e.g.
`services.payments-api.objective: Input should be less than 1`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from chabagan.domain.shared.time import parse_duration
from chabagan.domain.slo.config import (
    BUDGETING_METHODS,
    LONG_WINDOW_ASSUMPTIONS,
    MATCH_KEYS,
    TIER_ACTIONS,
    ExclusionRule,
    LatencySlo,
    SloConfig,
    SloConfigSet,
    Tier,
)

CONFIG_KINDS = ("slo", "safety", "agent", "platform")
_BOOL_MATCH_KEYS = {"is_canary", "mesh_rejected"}
_INT_MATCH_KEYS = {"attempt_number_gt"}


class ConfigError(ValueError):
    """A configuration file is missing, unreadable or invalid. `problems` lists each field error."""

    def __init__(self, source: str, problems: list[str]) -> None:
        self.source = source
        self.problems = problems
        super().__init__(f"invalid configuration in {source}: " + "; ".join(problems))


def _one_of(value: str, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise ValueError(f"{value!r} is not one of {list(allowed)}")
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _LatencyModel(_Strict):
    route: str = Field(min_length=1)
    threshold_ms: int = Field(gt=0)
    bad_minute_share: float = Field(gt=0, lt=1)
    objective: float = Field(gt=0, lt=1)
    budgeting_method: str

    _check_budgeting = field_validator("budgeting_method")(lambda v: _one_of(v, BUDGETING_METHODS))


class _ServiceModel(_Strict):
    edge_path: bool = True
    measured_at: str | None = None
    objective: float = Field(gt=0, lt=1)
    window_days: int = Field(gt=0)
    budgeting_method: str = "occurrences"
    latency: _LatencyModel | None = None
    min_events_short: int = Field(default=0, ge=0)
    min_events_long: int = Field(default=0, ge=0)

    _check_budgeting = field_validator("budgeting_method")(lambda v: _one_of(v, BUDGETING_METHODS))


class _ExclusionModel(_Strict):
    id: str = Field(min_length=1)
    enabled: bool = True
    match: dict[str, Any] = Field(min_length=1)

    @field_validator("match")
    @classmethod
    def _known_keys(cls, match: dict[str, Any]) -> dict[str, Any]:
        for key, value in match.items():
            if key not in MATCH_KEYS:
                raise ValueError(f"unknown match key {key!r}; allowed: {sorted(MATCH_KEYS)}")
            if key in _BOOL_MATCH_KEYS and not isinstance(value, bool):
                raise ValueError(f"match key {key!r} needs true or false, got {value!r}")
            if key in _INT_MATCH_KEYS and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ValueError(f"match key {key!r} needs a non-negative integer, got {value!r}")
        return match


class _TierModel(_Strict):
    tier: int = Field(gt=0)
    long: str
    short: str
    factor: float = Field(gt=0)
    action: str = "page"

    _check_action = field_validator("action")(lambda v: _one_of(v, TIER_ACTIONS))

    @model_validator(mode="after")
    def _windows(self) -> _TierModel:
        if parse_duration(self.long) <= parse_duration(self.short):
            raise ValueError(f"long window {self.long} must be longer than short window {self.short}")
        return self


class _BudgetModel(_Strict):
    requests_per_second: float = Field(gt=0)


class _SeverityModel(_Strict):
    subset_kinds: list[str] = Field(default_factory=list)


class _DetectorModel(_Strict):
    tick_seconds: int = Field(default=30, gt=0)
    group_window_seconds: int = Field(default=120, ge=0)


class _AnalysisModel(_Strict):
    max_queries_per_cycle: int = Field(default=50, gt=0)


class _TimezoneModel(_Strict):
    store: str = "UTC"
    display: str = "+06:00"


class _SloFileModel(_Strict):
    reading: str = "corrected"
    budget: _BudgetModel
    long_window_assumption: str = "sustained"
    services: dict[str, _ServiceModel] = Field(min_length=1)
    exclusions: list[_ExclusionModel] = Field(default_factory=list)
    burn_rate_ladder: list[_TierModel] = Field(min_length=1)
    severity: _SeverityModel = Field(default_factory=_SeverityModel)
    detector: _DetectorModel = Field(default_factory=_DetectorModel)
    analysis: _AnalysisModel = Field(default_factory=_AnalysisModel)
    timezone: _TimezoneModel = Field(default_factory=_TimezoneModel)

    _check_reading = field_validator("reading")(lambda v: _one_of(v, ("corrected", "part1")))
    _check_assumption = field_validator("long_window_assumption")(
        lambda v: _one_of(v, LONG_WINDOW_ASSUMPTIONS)
    )

    @field_validator("exclusions")
    @classmethod
    def _unique_rule_ids(cls, rules: list[_ExclusionModel]) -> list[_ExclusionModel]:
        seen: set[str] = set()
        for rule in rules:
            if rule.id in seen:
                raise ValueError(f"duplicate exclusion id {rule.id!r}")
            seen.add(rule.id)
        return rules

    @field_validator("burn_rate_ladder")
    @classmethod
    def _unique_tiers(cls, tiers: list[_TierModel]) -> list[_TierModel]:
        numbers = [t.tier for t in tiers]
        duplicates = sorted({n for n in numbers if numbers.count(n) > 1})
        if duplicates:
            raise ValueError(f"duplicate tier number(s) {duplicates}")
        return tiers


def _problems(error: ValidationError) -> list[str]:
    return [f"{'.'.join(str(p) for p in e['loc']) or '<root>'}: {e['msg']}" for e in error.errors()]


def _to_domain(model: _SloFileModel) -> SloConfigSet:
    rules = [ExclusionRule(id=r.id, enabled=r.enabled, match=dict(r.match)) for r in model.exclusions]
    ladder = [
        Tier(
            tier=t.tier,
            long=parse_duration(t.long),
            short=parse_duration(t.short),
            factor=t.factor,
            action=t.action,
        )
        for t in sorted(model.burn_rate_ladder, key=lambda t: t.tier)
    ]
    services = {
        name: SloConfig(
            service=name,
            objective=s.objective,
            window_days=s.window_days,
            budgeting=s.budgeting_method,
            exclusions=list(rules),
            ladder=list(ladder),
            long_window_assumption=model.long_window_assumption,
            latency=None
            if s.latency is None
            else LatencySlo(
                route=s.latency.route,
                threshold_ms=s.latency.threshold_ms,
                bad_minute_share=s.latency.bad_minute_share,
                objective=s.latency.objective,
                budgeting=s.latency.budgeting_method,
            ),
            min_events_short=s.min_events_short,
            min_events_long=s.min_events_long,
            edge_path=s.edge_path,
            measured_at=s.measured_at,
        )
        for name, s in model.services.items()
    }
    return SloConfigSet(
        reading=model.reading,
        requests_per_second=model.budget.requests_per_second,
        services=services,
        severity_subset_kinds=list(model.severity.subset_kinds),
        detector_tick_seconds=model.detector.tick_seconds,
        group_window_seconds=model.detector.group_window_seconds,
        max_queries_per_cycle=model.analysis.max_queries_per_cycle,
        display_offset=model.timezone.display,
    )


def parse_slo_config(data: Any, source: str = "slo.yaml") -> SloConfigSet:
    """Validate an already-parsed slo.yaml body (also used when the API changes the SLO)."""
    try:
        return _to_domain(_SloFileModel.model_validate(data))
    except ValidationError as error:
        raise ConfigError(source, _problems(error)) from error


def load_yaml(path: Path) -> dict[str, Any]:
    """Read one YAML file that must contain a mapping at the top level."""
    if not path.is_file():
        raise ConfigError(str(path), ["config file not found"])
    try:
        body = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ConfigError(str(path), [f"not valid YAML: {error}"]) from error
    if not isinstance(body, dict):
        raise ConfigError(str(path), ["top level must be a mapping (key: value)"])
    return body


def load_slo_config(config_dir: Path) -> SloConfigSet:
    """Load and validate `<config_dir>/slo.yaml`."""
    path = Path(config_dir) / "slo.yaml"
    return parse_slo_config(load_yaml(path), source=str(path))


def load_raw_configs(config_dir: Path) -> dict[str, dict[str, Any]]:
    """Read all four team config files as raw mappings (for config versioning; owners validate their own)."""
    return {kind: load_yaml(Path(config_dir) / f"{kind}.yaml") for kind in CONFIG_KINDS}
