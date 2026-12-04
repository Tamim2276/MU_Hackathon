"""Exact, rule-based normalisation of object names (BUILD_PLAN 4.9 step 3). No fuzzy matching anywhere.

`outbound|8080||ledger-service.payments.svc.cluster.local` -> `ledger-service`
`destinationrules/ledger-service.yaml`                      -> `DestinationRule/ledger-service`
`destinationrule/ledger-service` (audit resource)           -> `DestinationRule/ledger-service`
"""

from __future__ import annotations

import re

# Kubernetes / Istio resource kinds as they appear in repo folders (plural) and audit resources (singular).
KINDS: dict[str, str] = {
    "destinationrule": "DestinationRule",
    "virtualservice": "VirtualService",
    "envoyfilter": "EnvoyFilter",
    "deployment": "Deployment",
    "configmap": "ConfigMap",
    "kustomization": "Kustomization",
    "service": "Service",
    "gateway": "Gateway",
    "serviceentry": "ServiceEntry",
    "sidecar": "Sidecar",
}

_CLUSTER = re.compile(r"^(?:inbound|outbound)\|[^|]*\|[^|]*\|(?P<host>[^|]+)$")


def kind_of(word: str) -> str | None:
    """`destinationrules` / `destinationrule` / `DestinationRule` -> `DestinationRule`; unknown -> None."""
    w = word.strip().lower()
    if w in KINDS:
        return KINDS[w]
    if w.endswith("s") and w[:-1] in KINDS:
        return KINDS[w[:-1]]
    return None


def service_from_cluster(cluster: str | None) -> str | None:
    """Envoy cluster name -> the short service host name (first DNS label). Exact parsing only."""
    if not cluster:
        return None
    m = _CLUSTER.match(cluster.strip())
    host = m.group("host") if m else cluster.strip()
    return host.split(".")[0] or None


def object_from_path(path: str | None) -> tuple[str | None, str | None]:
    """Repo path `destinationrules/ledger-service.yaml` -> (`DestinationRule`, `ledger-service`)."""
    if not path:
        return None, None
    parts = [p for p in path.strip().split("/") if p]
    if len(parts) < 2:
        return None, None
    name = re.sub(r"\.ya?ml$", "", parts[-1])
    folder = parts[-2]
    kind = kind_of(folder)
    if kind is None:
        kind = kind_of(name)  # e.g. infra/mesh/kustomization.yaml
        if kind is not None:
            return kind, "/".join(parts[:-1])
        return None, None
    return kind, name


def object_from_resource(resource: str | None) -> tuple[str | None, str | None]:
    """Audit resource `configmap/ledger-limits` -> (`ConfigMap`, `ledger-limits`)."""
    if not resource or "/" not in resource:
        return None, None
    word, _, name = resource.strip().partition("/")
    kind = kind_of(word)
    return (kind, name) if kind and name else (None, None)


def same_object(a: str | None, b: str | None) -> bool:
    """Exact comparison after trimming; `fx-rates-service` never equals `fx-rates-cache`."""
    return a is not None and b is not None and a.strip() == b.strip()
