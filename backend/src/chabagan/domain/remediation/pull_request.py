"""Git pull-request remediation, pure parts (R11, R9): field-level revert, CI checks, when a sync lands.

field-level revert  only the attributed field moves; every other line of the file, a later EMERGENCY
                    change on the same object included, stays as Git has it (a plain `git revert`
                    of the whole commit would undo that too)
CI                  the changed document must still parse and satisfy the value rules
                    (config/safety.yaml `value_rules`): a 0 pool limit is rejected
sync                when the change reaches the cluster: an open deny window defers it to the window
                    end, Argo CD auto-sync after its delay, Flux on its next interval, no controller
                    at merge time
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from chabagan.domain.remediation.gitops import active_deny_end, owns
from chabagan.domain.telemetry.models import ControllerInfo

PR_STATUSES = ("open", "ci_passed", "ci_failed", "approved", "merged", "synced", "closed", "reverted")
SAGA_STEPS = ("open_pr", "ci", "approve", "merge", "sync")
_PART = re.compile(r"^([^\[\]]+)((?:\[\d+\])*)$")


@dataclass(frozen=True)
class PullRequest:
    id: str
    run_id: str
    action_id: str
    idempotency_key: str
    repo: str
    path: str
    target: str
    field: str
    previous: str | None  # value on main before the PR
    value: str  # value the PR sets
    branch: str
    base_sha: str
    head_sha: str
    title: str
    body: str
    status: str  # PR_STATUSES
    created_at: datetime
    diff: list[str] = field(default_factory=list)
    ci_report: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)  # saga steps done, in order (compensated in reverse)
    merged_at: datetime | None = None
    sync_due_at: datetime | None = None
    sync_reason: str = ""
    sync_controller: str | None = None
    synced_at: datetime | None = None
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SyncPlan:
    due_at: datetime
    reason: str
    controller: str | None
    deferred_by_window: bool = False


# ---- documents -----------------------------------------------------------------------------------------


def _parts(path: str) -> list[str | int]:
    out: list[str | int] = []
    for piece in path.split("."):
        m = _PART.match(piece)
        if not m:
            raise ValueError(f"bad field path {path!r}")
        out.append(m.group(1))
        out += [int(i) for i in re.findall(r"\[(\d+)\]", m.group(2))]
    return out


def typed(value: str | None) -> Any:
    """Write numbers as YAML numbers ("20" -> 20) so CI and humans read the file the usual way."""
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        try:
            return float(value)
        except ValueError:
            return value


def get_field(doc: Mapping[str, Any], path: str) -> str | None:
    node: Any = doc
    for key in _parts(path):
        if isinstance(key, int):
            if not isinstance(node, list) or key >= len(node):
                return None
            node = node[key]
        else:
            if not isinstance(node, Mapping) or key not in node:
                return None
            node = node[key]
    return None if node is None or isinstance(node, (dict, list)) else str(node)


def set_field(doc: Mapping[str, Any], path: str, value: str) -> dict[str, Any]:
    """A copy of `doc` with one field set; nothing else changes."""
    out: dict[str, Any] = copy.deepcopy(dict(doc))
    parts = _parts(path)
    node: Any = out
    for key, nxt in zip(parts, parts[1:], strict=False):
        if isinstance(key, int):
            while len(node) <= key:
                node.append({} if not isinstance(nxt, int) else [])
            node = node[key]
        else:
            if key not in node or not isinstance(node[key], (dict, list)):
                node[key] = [] if isinstance(nxt, int) else {}
            node = node[key]
    last = parts[-1]
    if isinstance(last, int):
        while len(node) <= last:
            node.append(None)
    node[last] = typed(value)
    return out


def object_path(target: str) -> str:
    """`DestinationRule/ledger-service` -> `destinationrules/ledger-service.yaml` (the infra/mesh layout)."""
    kind, _, name = target.partition("/")
    return f"{kind.lower()}s/{name}.yaml"


def base_document(target: str) -> dict[str, Any]:
    kind, _, name = target.partition("/")
    return {"apiVersion": "networking.istio.io/v1", "kind": kind, "metadata": {"name": name}, "spec": {}}


def spec_field(field_path: str) -> str:
    """Change events name fields under `spec` (`trafficPolicy...`); the document keeps them there."""
    return field_path if field_path.startswith(("spec.", "metadata.")) else f"spec.{field_path}"


# ---- CI ------------------------------------------------------------------------------------------------


def ci_errors(doc: Mapping[str, Any], value_rules: Mapping[str, Mapping[str, float]]) -> list[str]:
    """Schema + value checks on the document a PR would merge. Empty list = CI passes."""
    errors: list[str] = []
    for key in ("apiVersion", "kind", "metadata"):
        if key not in doc:
            errors.append(f"schema: missing top-level `{key}`")
    if not isinstance(doc.get("metadata"), Mapping) or not doc.get("metadata", {}).get("name"):
        errors.append("schema: metadata.name is required")
    for rule_field, rule in value_rules.items():
        if "[]" in rule_field:
            continue  # list-indexed rules are checked by the safety chain's value guard
        raw = get_field(doc, spec_field(rule_field))
        if raw is None:
            continue
        try:
            number = float(raw)
        except ValueError:
            errors.append(f"schema: {rule_field}={raw!r} is not a number")
            continue
        short = rule_field.rsplit(".", 1)[-1]
        if "min" in rule and number < float(rule["min"]):
            errors.append(f"value rule: {short}={raw} is below the minimum {float(rule['min']):g}")
        if "max" in rule and number > float(rule["max"]):
            errors.append(f"value rule: {short}={raw} is above the maximum {float(rule['max']):g}")
    return errors


# ---- sync ----------------------------------------------------------------------------------------------


def sync_plan(
    controllers: Sequence[ControllerInfo],
    repo: str,
    path: str,
    merged_at: datetime,
    sync_delay_seconds: int,
) -> SyncPlan:
    """When a merged change reaches the cluster, and why (deny window, auto-sync delay, Flux interval)."""
    owners = [c for c in controllers if owns(c, repo, path)]
    if not owners:
        return SyncPlan(merged_at, "no GitOps controller owns this path: applied at merge", None)
    windows = [(end, c) for c in owners if (end := active_deny_end(c, merged_at)) is not None]
    if windows:
        end, c = max(windows, key=lambda t: t[0])
        return SyncPlan(
            end,
            f"{c.name} is in a deny sync window: the merged revert syncs at the window end "
            f"{end.isoformat()} (held, not refused)",
            c.name,
            deferred_by_window=True,
        )
    timed: list[tuple[datetime, str, str]] = []
    for c in owners:
        if c.kind == "flux":
            every = c.interval_seconds or sync_delay_seconds
            timed.append(
                (
                    merged_at + timedelta(seconds=every),
                    f"Flux {c.name} reconciles every {every // 60} min: it picks up the merge within that",
                    c.name,
                )
            )
        elif c.auto_sync:
            timed.append(
                (
                    merged_at + timedelta(seconds=sync_delay_seconds),
                    f"Argo CD {c.name} auto-sync applies the merge after {sync_delay_seconds} s",
                    c.name,
                )
            )
        else:
            timed.append(
                (
                    merged_at + timedelta(seconds=sync_delay_seconds),
                    f"Argo CD {c.name} has no auto-sync: the saga requests a sync after the merge",
                    c.name,
                )
            )
    due, reason, name = max(timed, key=lambda t: t[0])  # the slowest owner decides when it is live
    return SyncPlan(due, reason, name)
