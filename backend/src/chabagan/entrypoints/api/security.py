"""Demo roles from headers (X-Actor, X-Role) and the permission matrix of plan 6.2."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header

from chabagan.domain.shared.errors import Forbidden, ValidationFailed

_CORE = frozenset(
    {"confirm_attribution", "approve_action", "execute_action", "close_incident", "reopen_incident"}
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "sre_oncall": _CORE
    | {"replay_scenario", "recompute", "change_severity", "kill_switch", "change_autonomy"},
    "platform_engineer": _CORE
    | {
        "replay_scenario",
        "recompute",
        "change_slo_config",
        "change_severity",
        "kill_switch",
        "change_autonomy",
        "release_app",
    },
    "service_owner": frozenset({"confirm_attribution"}),
    "eng_manager": frozenset({"change_severity", "kill_switch"}),
    "agent": frozenset(),  # the agent acts only through its tools, never with these permissions
    "viewer": frozenset(),  # no role header: may view everything, change nothing
}


def roles_with(permission: str) -> list[str]:
    return sorted(role for role, perms in ROLE_PERMISSIONS.items() if permission in perms)


@dataclass(frozen=True)
class Principal:
    actor: str
    role: str

    def can(self, permission: str) -> bool:
        return permission in ROLE_PERMISSIONS[self.role]


def current_principal(
    x_actor: str | None = Header(default=None),
    x_role: str | None = Header(default=None),
) -> Principal:
    role = x_role or "viewer"
    if role not in ROLE_PERMISSIONS:
        raise ValidationFailed(
            "X-Role", f"unknown role '{role}'; use one of {', '.join(sorted(ROLE_PERMISSIONS))}"
        )
    return Principal(actor=x_actor or "anonymous", role=role)


def require(permission: str) -> Callable[..., Principal]:
    def check(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if not principal.can(permission):
            raise Forbidden(permission, roles_with(permission))
        return principal

    return check


Viewer = Annotated[Principal, Depends(current_principal)]  # anyone, incl. no headers (view only)
