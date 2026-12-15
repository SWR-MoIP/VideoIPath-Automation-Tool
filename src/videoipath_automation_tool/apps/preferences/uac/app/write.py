"""User-facing UAC writes: setter edits via ``update()``, single auto-committed changes, transactions.

Every method here opens a transaction, stages one change and commits it, so they all share the
commit semantics of :class:`UacTransaction`: :class:`UacCommitConflictError` when the entity changed
on the server since it was read (nothing written), :class:`UacCommitError` when a write failed.
Permissions that do not fit this server raise :class:`UacInvalidPermissionsError` before staging.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Protocol

from videoipath_automation_tool.apps.preferences.uac.api import UacAPI
from videoipath_automation_tool.apps.preferences.uac.domain import (
    UacDomain,
    UacPermissionTemplate,
    UacResource,
    UacRole,
    UacUser,
)
from videoipath_automation_tool.apps.preferences.uac.model import (
    UacAuthMethod,
    UacDomainPermissions,
    UacLdapSelection,
    UacRolePermissions,
    UacRoleType,
    UacUserPermissions,
)
from videoipath_automation_tool.apps.preferences.uac.snapshot import UacSnapshot
from videoipath_automation_tool.apps.preferences.uac.transaction import UacCommitResult, UacTransaction

Editable = UacUser | UacRole | UacPermissionTemplate | UacDomain | UacResource


class _HasUacWriteState(Protocol):
    _uac_api: UacAPI
    _snapshot: UacSnapshot | None
    _logger: logging.Logger

    def _get_snapshot(self) -> UacSnapshot: ...

    def transaction(self) -> UacTransaction: ...


class UacWriteMixin:
    _uac_api: UacAPI
    _snapshot: UacSnapshot | None
    _logger: logging.Logger

    def transaction(self: _HasUacWriteState) -> UacTransaction:
        """Open a staged UAC unit of work bound to the app's snapshot."""
        return UacTransaction(self._uac_api, self._get_snapshot(), logger=self._logger)

    def update(self: _HasUacWriteState, obj: Editable | Sequence[Editable]) -> UacCommitResult:
        """Commit pending setter edits of users, roles, permission templates, domains or resources.

        Unapplied edits stay on the objects (after a conflict or failure), so ``update()`` can be
        called again once the cause is fixed. For batched changes use :meth:`transaction`.
        """
        transaction = self.transaction()
        transaction.update(obj)
        if not len(transaction):
            raise ValueError("No pending edits to flush.")
        return transaction.commit()

    # --- Users ---

    def create_user(
        self: _HasUacWriteState,
        name: str,
        *,
        password: str | None = None,
        active: bool = True,
        auth_method: UacAuthMethod = UacAuthMethod.LOCAL,
        description: str = "",
        email: str = "",
        full_name: str = "",
        home_domain: str = "grp:default",
        is_admin: bool = False,
        no_session: bool = False,
        organization: str = "",
        phone: str = "",
        ldap_servers: UacLdapSelection | None = None,
        permissions: UacUserPermissions | None = None,
    ) -> UacCommitResult:
        """Create a user. A local user (the default ``auth_method``) needs a ``password``."""
        transaction = self.transaction().create_user(
            name,
            password=password,
            active=active,
            auth_method=auth_method,
            description=description,
            email=email,
            full_name=full_name,
            home_domain=home_domain,
            is_admin=is_admin,
            no_session=no_session,
            organization=organization,
            phone=phone,
            ldap_servers=ldap_servers,
            permissions=permissions,
        )
        return transaction.commit()

    def update_user(
        self: _HasUacWriteState,
        user: UacUser | str,
        *,
        active: bool | None = None,
        auth_method: UacAuthMethod | None = None,
        description: str | None = None,
        email: str | None = None,
        full_name: str | None = None,
        home_domain: str | None = None,
        is_admin: bool | None = None,
        no_session: bool | None = None,
        organization: str | None = None,
        phone: str | None = None,
        ldap_servers: UacLdapSelection | None = None,
        password: str | None = None,
        permissions: UacUserPermissions | None = None,
        check_conflicts: bool = True,
    ) -> UacCommitResult:
        transaction = self.transaction().update_user(
            user,
            active=active,
            auth_method=auth_method,
            description=description,
            email=email,
            full_name=full_name,
            home_domain=home_domain,
            is_admin=is_admin,
            no_session=no_session,
            organization=organization,
            phone=phone,
            ldap_servers=ldap_servers,
            password=password,
            permissions=permissions,
        )
        return transaction.commit(check_conflicts=check_conflicts)

    def delete_user(self: _HasUacWriteState, user: UacUser | str, *, check_conflicts: bool = True) -> UacCommitResult:
        return self.transaction().delete_user(user).commit(check_conflicts=check_conflicts)

    # --- Roles ---

    def create_role(
        self: _HasUacWriteState,
        name: str,
        *,
        description: str = "",
        permissions: UacRolePermissions | None = None,
        role_type: UacRoleType = "domainRole",
    ) -> UacCommitResult:
        transaction = self.transaction().create_role(
            name,
            description=description,
            permissions=permissions,
            role_type=role_type,
        )
        return transaction.commit()

    def update_role(
        self: _HasUacWriteState,
        role: UacRole | str,
        *,
        name: str | None = None,
        description: str | None = None,
        permissions: UacRolePermissions | None = None,
        role_type: UacRoleType | None = None,
        check_conflicts: bool = True,
    ) -> UacCommitResult:
        transaction = self.transaction().update_role(
            role,
            name=name,
            description=description,
            permissions=permissions,
            role_type=role_type,
        )
        return transaction.commit(check_conflicts=check_conflicts)

    def delete_role(self: _HasUacWriteState, role: UacRole | str, *, check_conflicts: bool = True) -> UacCommitResult:
        return self.transaction().delete_role(role).commit(check_conflicts=check_conflicts)

    # --- Permission templates ---

    def create_permission_template(
        self: _HasUacWriteState,
        name: str,
        *,
        description: str = "",
        permissions: UacDomainPermissions | None = None,
    ) -> UacCommitResult:
        transaction = self.transaction().create_permission_template(
            name,
            description=description,
            permissions=permissions,
        )
        return transaction.commit()

    def update_permission_template(
        self: _HasUacWriteState,
        template: UacPermissionTemplate | str,
        *,
        name: str | None = None,
        description: str | None = None,
        permissions: UacDomainPermissions | None = None,
        check_conflicts: bool = True,
    ) -> UacCommitResult:
        transaction = self.transaction().update_permission_template(
            template,
            name=name,
            description=description,
            permissions=permissions,
        )
        return transaction.commit(check_conflicts=check_conflicts)

    def delete_permission_template(
        self: _HasUacWriteState,
        template: UacPermissionTemplate | str,
        *,
        check_conflicts: bool = True,
    ) -> UacCommitResult:
        return self.transaction().delete_permission_template(template).commit(check_conflicts=check_conflicts)

    # --- Domains ---

    def create_domain(self: _HasUacWriteState, name: str, *, description: str = "") -> UacCommitResult:
        """Create a domain; its server-assigned id is in ``result.created_ids``."""
        return self.transaction().create_domain(name, description=description).commit()

    def update_domain(
        self: _HasUacWriteState,
        domain: UacDomain | str,
        *,
        name: str | None = None,
        description: str | None = None,
        check_conflicts: bool = True,
    ) -> UacCommitResult:
        transaction = self.transaction().update_domain(domain, name=name, description=description)
        return transaction.commit(check_conflicts=check_conflicts)

    def delete_domain(
        self: _HasUacWriteState, domain: UacDomain | str, *, check_conflicts: bool = True
    ) -> UacCommitResult:
        return self.transaction().delete_domain(domain).commit(check_conflicts=check_conflicts)

    # --- Resources (domain memberships) ---

    def set_resource_domains(
        self: _HasUacWriteState,
        resource: UacResource,
        domains: Sequence[UacDomain | str],
        *,
        check_conflicts: bool = True,
    ) -> UacCommitResult:
        """Set the domains of a resource (ids, names or domain objects); ``[]`` removes all memberships."""
        transaction = self.transaction().set_resource_domains(resource, domains)
        return transaction.commit(check_conflicts=check_conflicts)


__all__ = ["UacWriteMixin"]
