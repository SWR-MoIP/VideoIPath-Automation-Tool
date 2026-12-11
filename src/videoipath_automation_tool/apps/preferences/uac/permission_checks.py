"""Checks staged UAC permissions against what this VideoIPath server supports.

Resource types, their verbs and the default roles differ between VideoIPath versions. VideoIPath
rejects a verb a resource type does not have and a resource type the role type cannot hold, but it
silently drops role permissions on resource types it does not know and stores references to roles
or permission templates that do not exist. UAC therefore checks staged permissions before anything
is staged, against the server's own catalog (verified on 2024.4.30, 2025.4.27 and 2026.4.2).

Entries that are unchanged from the server's record are not checked, so an unrelated update of an
entity that already holds outdated entries (e.g. after a server upgrade) still goes through.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, get_args

from videoipath_automation_tool.apps.preferences.uac.errors import UacInvalidPermissionsError
from videoipath_automation_tool.apps.preferences.uac.model import (
    UacAdhocPermissions,
    UacApiPermissionTemplate,
    UacApiRole,
    UacApiUser,
    UacDomainPermissions,
    UacPermissionRule,
    UacRolePermissions,
    UacRoleType,
    UacTemplatePermissions,
    UacUserPermissions,
)

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.preferences.uac.snapshot import UacSnapshot


def check_role(
    snapshot: UacSnapshot,
    role_id: str,
    *,
    role_type: str,
    permissions: UacRolePermissions,
    baseline: UacApiRole | None,
    server_version: str | None,
) -> None:
    """Every changed resource type must exist on this server, fit ``role_type`` and offer the verbs."""
    problems: list[str] = []
    if role_type not in _ROLE_TYPES:
        problems.append(f"role type {role_type!r} is unknown (use {' or '.join(map(repr, _ROLE_TYPES))})")
    else:
        kept = baseline.permissions.by_resource_type if baseline is not None and baseline.type == role_type else {}
        for type_id, rule in permissions.by_resource_type.items():
            if kept.get(type_id) != rule:
                problems.extend(_rule_problems(snapshot, role_type, type_id, rule))
    _raise_if_any("role", role_id, problems, server_version)


def check_template(
    snapshot: UacSnapshot,
    template_id: str,
    *,
    permissions: UacDomainPermissions,
    baseline: UacApiPermissionTemplate | None,
    server_version: str | None,
) -> None:
    """Every newly referenced role must exist on this server."""
    kept = set(_role_ids(baseline.domain_permissions)) if baseline is not None else set()
    problems = _missing_roles(snapshot, _role_ids(permissions), kept)
    _raise_if_any("permission_template", template_id, problems, server_version)


def check_user(
    snapshot: UacSnapshot,
    user_id: str,
    *,
    permissions: UacUserPermissions,
    baseline: UacApiUser | None,
    server_version: str | None,
) -> None:
    """The referenced permission template, or every newly referenced role, must exist on this server."""
    problems: list[str] = []
    current = baseline.permissions if baseline is not None else None
    if isinstance(permissions, UacTemplatePermissions):
        unchanged = isinstance(current, UacTemplatePermissions) and current.template_id == permissions.template_id
        if not unchanged and snapshot.get_permission_template(permissions.template_id) is None:
            problems.append(f"permission template '{permissions.template_id}' does not exist on this server")
    else:
        kept = set(_role_ids(current.permissions)) if isinstance(current, UacAdhocPermissions) else set()
        problems = _missing_roles(snapshot, _role_ids(permissions.permissions), kept)
    _raise_if_any("user", user_id, problems, server_version)


def check_resource_type(snapshot: UacSnapshot, key: str, *, server_version: str | None) -> None:
    """A new membership's resource type must exist on this server (VideoIPath rejects unknown types)."""
    type_id = key.split(":", 1)[0]
    if snapshot.get_resource_type(type_id) is None:
        problems = [f"'{type_id}' is not a resource type of this server"]
        _raise_if_any("resource", key, problems, server_version)


# --- Internal ---

_ROLE_TYPES: tuple[str, ...] = get_args(UacRoleType)


def _rule_problems(snapshot: UacSnapshot, role_type: str, type_id: str, rule: UacPermissionRule) -> list[str]:
    resource_type = snapshot.get_resource_type(type_id)
    if resource_type is None:
        return [f"'{type_id}' is not a resource type of this server (VideoIPath would drop it silently)"]
    if resource_type.role_type != role_type:
        holder = f"only a {resource_type.role_type}" if resource_type.role_type else "no role"
        return [
            f"'{type_id}' ({resource_type.name}) has domain mode '{resource_type.domain_mode}': {holder} can hold it"
        ]
    illegal = [verb for verb in rule.verbs if verb not in resource_type.verbs]
    if illegal:
        return [f"'{type_id}' ({resource_type.name}) offers {', '.join(resource_type.verbs)}, not {', '.join(illegal)}"]
    return []


def _role_ids(permissions: UacDomainPermissions) -> list[str]:
    assignments = [permissions.global_, permissions.home, *permissions.specific.values()]
    return list(dict.fromkeys(role_id for assignment in assignments for role_id in assignment.role_ids))


def _missing_roles(snapshot: UacSnapshot, role_ids: Iterable[str], kept: set[str]) -> list[str]:
    return [
        f"role '{role_id}' does not exist on this server (default roles differ between VideoIPath versions)"
        for role_id in role_ids
        if role_id not in kept and snapshot.get_role(role_id) is None
    ]


def _raise_if_any(kind: str, entity_id: str, problems: list[str], server_version: str | None) -> None:
    if problems:
        raise UacInvalidPermissionsError(kind, entity_id, problems, server_version=server_version)


__all__ = ["check_resource_type", "check_role", "check_template", "check_user"]
