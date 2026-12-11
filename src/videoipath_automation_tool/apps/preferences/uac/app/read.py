from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from videoipath_automation_tool.apps.preferences.uac.api import UacAPI
from videoipath_automation_tool.apps.preferences.uac.snapshot import UacSection, UacSnapshot

if TYPE_CHECKING:
    from collections.abc import Iterable

    from videoipath_automation_tool.apps.preferences.uac.domain import (
        UacDomain,
        UacLdapServer,
        UacPasswordPolicy,
        UacPermissionTemplate,
        UacResource,
        UacResourceType,
        UacRole,
        UacUser,
    )


class _HasUacReadState(Protocol):
    _uac_api: UacAPI
    _snapshot: UacSnapshot | None


class UacReadMixin:
    _uac_api: UacAPI
    _snapshot: UacSnapshot | None

    def refresh(self: _HasUacReadState, section: UacSection | None = None, *, discard_pending: bool = False) -> None:
        """Reload one UAC section, or every section loaded so far.

        Raises:
            UacPendingEditsError: setter edits are pending for the refreshed section(s). Commit them
                with :meth:`update`, or pass ``discard_pending=True`` to drop them.
        """
        self._get_snapshot().refresh(section, discard_pending=discard_pending)

    @property
    def users(self: _HasUacReadState) -> list[UacUser]:
        return self._get_snapshot().users

    def get_users(self: _HasUacReadState, *, detail: bool = False) -> list[UacUser]:
        return self._get_snapshot().get_users(detail=detail)

    def get_user(self: _HasUacReadState, user_id: str) -> UacUser | None:
        return self._get_snapshot().get_user(user_id)

    def find_user_by_name(self: _HasUacReadState, name: str) -> UacUser | None:
        return self._get_snapshot().find_user_by_name(name)

    @property
    def roles(self: _HasUacReadState) -> list[UacRole]:
        return self.get_roles()

    def get_roles(self: _HasUacReadState) -> list[UacRole]:
        return self._get_snapshot().get_roles()

    def get_role(self: _HasUacReadState, role_id: str) -> UacRole | None:
        return self._get_snapshot().get_role(role_id)

    def find_role_by_name(self: _HasUacReadState, name: str) -> UacRole | None:
        return self._get_snapshot().find_role_by_name(name)

    @property
    def permission_templates(self: _HasUacReadState) -> list[UacPermissionTemplate]:
        return self.get_permission_templates()

    def get_permission_templates(self: _HasUacReadState) -> list[UacPermissionTemplate]:
        return self._get_snapshot().get_permission_templates()

    def get_permission_template(self: _HasUacReadState, template_id: str) -> UacPermissionTemplate | None:
        return self._get_snapshot().get_permission_template(template_id)

    def find_permission_template_by_name(self: _HasUacReadState, name: str) -> UacPermissionTemplate | None:
        return self._get_snapshot().find_permission_template_by_name(name)

    # --- Domains ---

    @property
    def domains(self: _HasUacReadState) -> list[UacDomain]:
        return self._get_snapshot().get_domains()

    def get_domains(self: _HasUacReadState) -> list[UacDomain]:
        return self._get_snapshot().get_domains()

    def get_domain(self: _HasUacReadState, domain_id: str) -> UacDomain | None:
        return self._get_snapshot().get_domain(domain_id)

    def find_domain_by_name(self: _HasUacReadState, name: str) -> UacDomain | None:
        return self._get_snapshot().find_domain_by_name(name)

    def resolve_domain_ids(self: _HasUacReadState, domains: Iterable[UacDomain | str]) -> list[str]:
        """Domain ids for domain objects, ids or names.

        Raises:
            UacEntityNotFoundError: a domain does not exist.
            ValueError: a name matches several domains.
        """
        return self._get_snapshot().resolve_domain_ids(domains)

    def get_domain_names(self: _HasUacReadState, domain_ids: Iterable[str]) -> list[str]:
        """Domain names for ``domain_ids``, in the same order."""
        return self._get_snapshot().get_domain_names(domain_ids)

    # --- Resources (domain memberships) ---

    @property
    def resources(self: _HasUacReadState) -> list[UacResource]:
        return self._get_snapshot().get_resources()

    def get_resources(self: _HasUacReadState) -> list[UacResource]:
        """Every resource that is a member of at least one domain."""
        return self._get_snapshot().get_resources()

    def get_resource(self: _HasUacReadState, resource_type: str, resource_id: str) -> UacResource:
        """Domain memberships of one resource, e.g. ``get_resource("device", "device1")`` or ``("profile", id)``.

        Always returns a view; a resource without memberships has ``domains == []``.
        """
        return self._get_snapshot().get_resource(resource_type, resource_id)

    # --- Read-only configuration ---

    @property
    def ldap_servers(self: _HasUacReadState) -> list[UacLdapServer]:
        return self.get_ldap_servers()

    def get_ldap_servers(self: _HasUacReadState) -> list[UacLdapServer]:
        return self._get_snapshot().get_ldap_servers()

    @property
    def password_policy(self: _HasUacReadState) -> UacPasswordPolicy:
        return self.get_password_policy()

    def get_password_policy(self: _HasUacReadState) -> UacPasswordPolicy:
        return self._get_snapshot().get_password_policy()

    # --- Permission catalog ---

    @property
    def resource_types(self: _HasUacReadState) -> list[UacResourceType]:
        """Resource types this server knows: what role permissions and domain memberships may use.

        Read from the server, because the catalog differs between VideoIPath versions.
        """
        return self._get_snapshot().get_resource_types()

    def get_resource_types(self: _HasUacReadState) -> list[UacResourceType]:
        return self._get_snapshot().get_resource_types()

    def get_resource_type(self: _HasUacReadState, type_id: str) -> UacResourceType | None:
        """One resource type by id, e.g. ``get_resource_type("device")``; ``None`` if this server has no such type."""
        return self._get_snapshot().get_resource_type(type_id)

    def _get_snapshot(self: _HasUacReadState) -> UacSnapshot:
        if self._snapshot is None:
            self._snapshot = UacSnapshot(fetcher=self._uac_api)
        return self._snapshot


__all__ = ["UacReadMixin"]
