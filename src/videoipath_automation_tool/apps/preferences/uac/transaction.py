"""Staged UAC unit of work: conflict-checked before writing, with visible partial results.

Lifecycle (same as Inspect): stage changes (keyword methods or ``update(obj)`` for setter edits),
then ``commit()``. Before anything is written, every staged user, role, permission template, domain
and resource is re-read from the server; if any changed since it was staged,
:class:`UacCommitConflictError` is raised and nothing is written. ``rebase()`` moves the staged
changes onto the current state.

Unlike Inspect's single ``updateTopology`` call, UAC writes cannot be atomic: each user action is
its own request, and every other collection (resources, permission templates, roles, domains) is
one PATCH. A commit can therefore be partially applied. It then raises :class:`UacCommitError`, whose ``result`` lists
every applied and failed operation. Failed operations stay staged, so ``rebase()`` + ``commit()``
retries exactly those.

Permissions are checked against the server's catalog when they are staged (see
:mod:`permission_checks`): the catalog differs between VideoIPath versions, and the server silently
drops resource types it does not know.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from types import TracebackType
from typing import TYPE_CHECKING, Any, Self, TypeVar

import requests
from pydantic import BaseModel, Field, ValidationError

from videoipath_automation_tool.apps.preferences.uac import permission_checks
from videoipath_automation_tool.apps.preferences.uac.errors import (
    UacCommitConflictError,
    UacCommitError,
    UacConflict,
    UacEntityNotFoundError,
    UacError,
    UacRequestError,
)
from videoipath_automation_tool.apps.preferences.uac.model import (
    UacAction,
    UacApiDomain,
    UacApiDomainWrite,
    UacApiPermissionTemplate,
    UacApiPermissionTemplateWrite,
    UacApiResource,
    UacApiRole,
    UacApiRoleWrite,
    UacApiUser,
    UacApiUserWrite,
    UacAuthMethod,
    UacDescription,
    UacDomainPermissions,
    UacKind,
    UacLdapSelection,
    UacRolePermissions,
    UacRoleType,
    UacUserPermissions,
)
from videoipath_automation_tool.connector.errors import ApiError
from videoipath_automation_tool.connector.models.request_rest_v2 import Action, RequestV2Patch
from videoipath_automation_tool.connector.models.response_rest_v2 import ResponseV2Patch
from videoipath_automation_tool.utils.cross_app_models import FrozenModel, InternalModel
from videoipath_automation_tool.utils.cross_app_utils import field_diffs, format_repr

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.preferences.uac.api import UacAPI
    from videoipath_automation_tool.apps.preferences.uac.domain import (
        UacDomain,
        UacPermissionTemplate,
        UacResource,
        UacRole,
        UacUser,
    )
    from videoipath_automation_tool.apps.preferences.uac.snapshot import UacSection, UacSnapshot

    Editable = UacUser | UacRole | UacPermissionTemplate | UacDomain | UacResource
else:
    Editable = Any


class UacOperationResult(FrozenModel):
    """Outcome of one staged UAC operation.

    ``applied`` operations were accepted by the server. ``changed`` is ``False`` for an applied
    update the server ignored because nothing differed. Failed operations carry ``message`` and
    the original ``error``. For resources, ``action`` is what was sent: ``add`` creates the
    membership, ``remove`` deletes it (no domains left), ``update`` changes it.
    """

    kind: UacKind
    action: UacAction
    entity_id: str
    applied: bool
    changed: bool = False
    revision: str | None = None
    message: str | None = None
    error: Exception | None = Field(default=None, exclude=True, repr=False)

    @property
    def ok(self) -> bool:
        return self.applied

    def __repr__(self) -> str:
        return format_repr(
            self,
            kind=self.kind,
            action=self.action,
            id=self.entity_id,
            applied=self.applied,
            changed=self.changed if self.applied else None,
            message=self.message,
        )

    __str__ = __repr__


class UacCommitResult(FrozenModel):
    """Every operation outcome of one ``commit()``.

    ``commit()`` returns this only when every operation was applied. If some failed, it raises
    :class:`UacCommitError` with this result attached as ``error.result``.
    """

    operations: list[UacOperationResult]
    refresh_errors: list[Exception] = Field(default_factory=list, exclude=True, repr=False)

    @property
    def ok(self) -> bool:
        return all(operation.applied for operation in self.operations)

    @property
    def partial(self) -> bool:
        """``True`` if some operations were applied and others failed."""
        return bool(self.applied) and bool(self.failed)

    @property
    def applied(self) -> list[UacOperationResult]:
        return [operation for operation in self.operations if operation.applied]

    @property
    def failed(self) -> list[UacOperationResult]:
        return [operation for operation in self.operations if not operation.applied]

    @property
    def unchanged(self) -> list[UacOperationResult]:
        """Applied operations the server reported as no-ops."""
        return [operation for operation in self.applied if not operation.changed]

    @property
    def applied_ids(self) -> list[str]:
        return [operation.entity_id for operation in self.applied]

    @property
    def created_ids(self) -> list[str]:
        return [operation.entity_id for operation in self.applied if operation.action == "add"]

    @property
    def failed_ids(self) -> list[str]:
        return [operation.entity_id for operation in self.failed]

    def __repr__(self) -> str:
        return format_repr(
            self,
            applied=len(self.applied),
            unchanged=len(self.unchanged) or None,
            failed=len(self.failed) or None,
        )

    __str__ = __repr__


class UacTransaction:
    """Staged UAC unit of work; see the module docstring for the commit semantics.

    Use it as a context manager: leaving the block without ``commit()`` discards it (with a
    warning). Setter edits flushed with :meth:`update` that are not applied by a commit are put
    back on their objects, so they stay visible and can be retried.
    """

    def __init__(
        self,
        api: UacAPI,
        snapshot: UacSnapshot,
        logger: logging.Logger | None = None,
    ) -> None:
        self._api = api
        self._snapshot = snapshot
        self._logger = logger or logging.getLogger("videoipath_automation_tool_uac_txn")
        self._operations: dict[tuple[UacKind, str], _StagedOperation] = {}
        self._committed = False
        self._discarded = False

    # --- Context manager ---

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if exc_type is not None:
            self.discard()
            return
        if not self._committed and not self._discarded:
            if self._operations:
                self._logger.warning(
                    "UAC transaction exited with %d staged operation(s) and no successful commit(); discarding.",
                    len(self._operations),
                )
            self.discard()

    # --- Introspection ---

    @property
    def staged(self) -> list[tuple[UacKind, UacAction, str]]:
        return [(operation.kind, operation.action, operation.entity_id) for operation in self._operations.values()]

    def __len__(self) -> int:
        return len(self._operations)

    def __repr__(self) -> str:
        return format_repr(
            self,
            staged=len(self._operations),
            committed=self._committed or None,
            discarded=self._discarded or None,
        )

    __str__ = __repr__

    # --- Staging: domain objects ---

    def update(self, obj: Editable | Sequence[Editable]) -> UacTransaction:
        """Flush pending setter edits of users, roles, templates, domains or resources into this transaction.

        The edits move from the objects into the transaction. If a commit does not apply them,
        they are put back on the objects. Returns ``self`` for chaining.
        """
        self._ensure_open()
        objects = _as_objects(obj)
        if not objects:
            raise ValueError("Nothing to update.")

        pending: list[tuple[UacKind, str, dict[str, Any]]] = []
        for item in objects:
            kind = _kind_of(item)
            if item.snapshot is not self._snapshot:
                raise ValueError(f"UAC {kind} '{item.id}' belongs to a different app instance.")
            edits = self._snapshot.get_staged_edits(kind, item.id)
            if edits:
                pending.append((kind, item.id, edits))

        self._snapshot.ensure_user_details(entity_id for kind, entity_id, _ in pending if kind == "user")
        for kind, entity_id, edits in pending:  # check all before staging any
            if kind == "user":
                _validate_user_intents(edits)
            self._check_permissions(kind, entity_id, edits, self._record(kind, entity_id))
        for kind, entity_id, edits in pending:
            self._stage_update(kind, entity_id, edits)
            self._operations[(kind, entity_id)].snapshot_backed = True
        for kind, entity_id, _ in pending:
            self._snapshot.clear_staged(kind=kind, entity_id=entity_id)
        return self

    # --- Staging: users ---

    def create_user(
        self,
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
    ) -> UacTransaction:
        """Stage a new user. A local user (the default ``auth_method``) needs a ``password``."""
        if auth_method is UacAuthMethod.LOCAL and not password:
            raise ValueError(f"A password is required to create the local user '{name}'.")
        payload = UacApiUserWrite(
            active=active,
            authMethod=auth_method,
            description=description,
            email=email,
            fullName=full_name,
            ldapServers=ldap_servers or UacLdapSelection(),
            noSession=no_session,
            organization=organization,
            phone=phone,
            isAdmin=is_admin,
            homeDomain=home_domain,
            password=password,
            permissions=permissions,
        )
        if permissions is not None:
            permission_checks.check_user(
                self._snapshot, name, permissions=permissions, baseline=None, server_version=self._api.server_version
            )
        self._stage("user", "add", name, payload=payload)
        return self

    def update_user(
        self,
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
    ) -> UacTransaction:
        fields = {
            "active": active,
            "authMethod": auth_method,
            "description": description,
            "email": email,
            "fullName": full_name,
            "ldapServers": ldap_servers,
            "noSession": no_session,
            "organization": organization,
            "phone": phone,
            "isAdmin": is_admin,
            "homeDomain": home_domain,
            "password": password,
            "permissions": permissions,
        }
        intents = {key: value for key, value in fields.items() if value is not None}
        if not intents:
            raise ValueError("At least one user field must be supplied.")
        _validate_user_intents(intents)
        self._stage_update("user", self._resolve_user_id(user), intents)
        return self

    def delete_user(self, user: UacUser | str) -> UacTransaction:
        user_id = self._resolve_user_id(user)
        self._stage("user", "remove", user_id, baseline=self._record("user", user_id))
        return self

    # --- Staging: roles ---

    def create_role(
        self,
        name: str,
        *,
        description: str = "",
        permissions: UacRolePermissions | None = None,
        role_type: UacRoleType = "domainRole",
    ) -> UacTransaction:
        """Stage a new role. ``permissions`` must fit this server's catalog (see ``uac.resource_types``)."""
        payload = UacApiRoleWrite(
            desc=UacDescription(label=name, desc=description),
            permissions=permissions or UacRolePermissions(),
            type=role_type,
        )
        permission_checks.check_role(
            self._snapshot,
            name,
            role_type=payload.type,
            permissions=payload.permissions,
            baseline=None,
            server_version=self._api.server_version,
        )
        self._stage("role", "add", name, payload=payload)
        return self

    def update_role(
        self,
        role: UacRole | str,
        *,
        name: str | None = None,
        description: str | None = None,
        permissions: UacRolePermissions | None = None,
        role_type: UacRoleType | None = None,
    ) -> UacTransaction:
        fields = {"name": name, "description": description, "permissions": permissions, "type": role_type}
        intents = {key: value for key, value in fields.items() if value is not None}
        if not intents:
            raise ValueError("At least one role field must be supplied.")
        self._stage_update("role", self._resolve_role_id(role), intents)
        return self

    def delete_role(self, role: UacRole | str) -> UacTransaction:
        role_id = self._resolve_role_id(role)
        self._stage("role", "remove", role_id, baseline=self._record("role", role_id))
        return self

    # --- Staging: permission templates ---

    def create_permission_template(
        self,
        name: str,
        *,
        description: str = "",
        permissions: UacDomainPermissions | None = None,
    ) -> UacTransaction:
        payload = UacApiPermissionTemplateWrite(
            desc=UacDescription(label=name, desc=description),
            domainPermissions=permissions or UacDomainPermissions(),
        )
        permission_checks.check_template(
            self._snapshot,
            name,
            permissions=payload.domain_permissions,
            baseline=None,
            server_version=self._api.server_version,
        )
        self._stage("permission_template", "add", name, payload=payload)
        return self

    def update_permission_template(
        self,
        template: UacPermissionTemplate | str,
        *,
        name: str | None = None,
        description: str | None = None,
        permissions: UacDomainPermissions | None = None,
    ) -> UacTransaction:
        fields = {"name": name, "description": description, "domainPermissions": permissions}
        intents = {key: value for key, value in fields.items() if value is not None}
        if not intents:
            raise ValueError("At least one permission-template field must be supplied.")
        self._stage_update("permission_template", self._resolve_template_id(template), intents)
        return self

    def delete_permission_template(self, template: UacPermissionTemplate | str) -> UacTransaction:
        template_id = self._resolve_template_id(template)
        baseline = self._record("permission_template", template_id)
        self._stage("permission_template", "remove", template_id, baseline=baseline)
        return self

    # --- Staging: domains ---

    def create_domain(self, name: str, *, description: str = "") -> UacTransaction:
        """Stage a new domain; the server assigns its id (``created_ids`` of the commit result)."""
        payload = UacApiDomainWrite(desc=UacDescription(label=name, desc=description))
        self._stage("domain", "add", name, payload=payload)
        return self

    def update_domain(
        self,
        domain: UacDomain | str,
        *,
        name: str | None = None,
        description: str | None = None,
    ) -> UacTransaction:
        fields = {"name": name, "description": description}
        intents = {key: value for key, value in fields.items() if value is not None}
        if not intents:
            raise ValueError("At least one domain field must be supplied.")
        self._stage_update("domain", self._resolve_domain_id(domain), intents)
        return self

    def delete_domain(self, domain: UacDomain | str) -> UacTransaction:
        domain_id = self._resolve_domain_id(domain)
        self._stage("domain", "remove", domain_id, baseline=self._record("domain", domain_id))
        return self

    # --- Staging: resources (domain memberships) ---

    def set_resource_domains(self, resource: UacResource, domains: Sequence[UacDomain | str]) -> UacTransaction:
        """Stage the domains of a resource (ids, names or domain objects); ``[]`` removes all."""
        if isinstance(domains, str):
            raise TypeError("domains must be a sequence of domains, not a single string.")
        if resource.snapshot is not self._snapshot:
            raise ValueError(f"UAC resource '{resource.id}' belongs to a different app instance.")
        self._stage_update("resource", resource.id, {"domains": self._snapshot.resolve_domain_ids(domains)})
        return self

    # --- Commit lifecycle ---

    def commit(self, check_conflicts: bool = True) -> UacCommitResult:
        """Check for conflicts, write every staged operation, and refresh the affected objects.

        Returns the result when every operation was applied; the transaction is then closed.

        Raises:
            UacCommitConflictError: a staged entity changed on the server since staging (only with
                ``check_conflicts``). Nothing was written; ``rebase()`` and commit again, or commit
                with ``check_conflicts=False``.
            UacCommitError: at least one operation failed while writing; others may have been
                applied (``error.partial``). ``error.result`` lists every outcome. Failed operations
                stay staged for ``rebase()`` + ``commit()``.
        """
        self._ensure_open()
        if not self._operations:
            raise ValueError("Nothing staged; commit aborted.")

        try:
            current = self._fetch_current()
            if check_conflicts:
                self._check_conflicts(current)
        except BaseException:
            self._restage(self._operations.values())
            raise

        results = self._write_users(current)
        # Referencing collections first, so references to a role or domain removed in this commit
        # are gone before it is: templates reference roles; users, resources and templates domains.
        # (Created roles and domains get server-assigned ids, so nothing here can reference them.)
        results += self._write_collection("resource", current)
        results += self._write_collection("permission_template", current)
        results += self._write_collection("role", current)
        results += self._write_collection("domain", current)

        result = UacCommitResult(operations=results, refresh_errors=self._refresh_snapshot(results))
        self._settle(result)
        if result.failed:
            self._logger.warning("UAC commit: %d applied, %d failed.", len(result.applied), len(result.failed))
            raise UacCommitError(result) from result.failed[0].error
        self._committed = True
        self._logger.debug("UAC commit applied %d operation(s).", len(results))
        return result

    def rebase(self) -> UacTransaction:
        """Re-read the server state of every staged entity, keeping the staged changes.

        Use after :class:`UacCommitConflictError` (or a failed commit) to move the staged changes
        onto the current state; then ``commit()`` again. Staged fields overwrite concurrent changes
        to the same fields (last writer wins for them).
        """
        self._ensure_open()
        current = self._fetch_current()
        missing = [
            (operation.kind, operation.entity_id)
            for operation in self._operations.values()
            if operation.action != "add"
            and operation.kind != "resource"  # a resource without memberships has no item
            and (operation.kind, operation.entity_id) not in current
        ]
        if missing:
            kind, entity_id = missing[0]
            raise UacEntityNotFoundError(entity_id, kind)
        for key, operation in self._operations.items():
            if operation.action != "add":
                operation.baseline = current.get(key)
                operation.expect_absent = operation.baseline is None
        return self

    def discard(self) -> None:
        """Drop all staged operations; the transaction can no longer be committed."""
        self._operations.clear()
        self._discarded = True

    # --- Internal: staging ---

    def _ensure_open(self) -> None:
        if self._committed:
            raise RuntimeError("This transaction was already committed; open a new one.")
        if self._discarded:
            raise RuntimeError("This transaction was discarded; open a new one.")

    def _stage_update(self, kind: UacKind, entity_id: str, intents: dict[str, Any]) -> None:
        baseline = self._record(kind, entity_id)
        self._check_permissions(kind, entity_id, intents, baseline)
        # Only a resource can lack a record: it has no memberships yet, and must not get any concurrently.
        self._stage(kind, "update", entity_id, baseline=baseline, intents=intents, expect_absent=baseline is None)

    def _check_permissions(
        self, kind: UacKind, entity_id: str, intents: dict[str, Any], baseline: BaseModel | None
    ) -> None:
        """Check staged permissions against this server (see :mod:`permission_checks`) before staging them."""
        existing = self._operations.get((kind, entity_id))
        merged = {**(existing.intents if existing is not None else {}), **intents}
        version = self._api.server_version
        if kind == "role" and isinstance(baseline, UacApiRole) and ({"permissions", "type"} & intents.keys()):
            permission_checks.check_role(
                self._snapshot,
                entity_id,
                role_type=merged.get("type", baseline.type),
                permissions=UacRolePermissions.model_validate(merged.get("permissions", baseline.permissions)),
                baseline=baseline,
                server_version=version,
            )
        elif (
            kind == "permission_template"
            and isinstance(baseline, UacApiPermissionTemplate)
            and "domainPermissions" in intents
        ):
            permission_checks.check_template(
                self._snapshot,
                entity_id,
                permissions=UacDomainPermissions.model_validate(merged["domainPermissions"]),
                baseline=baseline,
                server_version=version,
            )
        elif kind == "user" and isinstance(baseline, UacApiUser) and "permissions" in intents:
            permissions = UacApiUserWrite.model_validate({"permissions": merged["permissions"]}).permissions
            if permissions is not None:
                permission_checks.check_user(
                    self._snapshot, entity_id, permissions=permissions, baseline=baseline, server_version=version
                )
        elif kind == "resource" and baseline is None:
            permission_checks.check_resource_type(self._snapshot, entity_id, server_version=version)

    def _stage(
        self,
        kind: UacKind,
        action: UacAction,
        entity_id: str,
        *,
        baseline: BaseModel | None = None,
        payload: BaseModel | None = None,
        intents: dict[str, Any] | None = None,
        expect_absent: bool = False,
    ) -> None:
        self._ensure_open()
        key = (kind, entity_id)
        existing = self._operations.get(key)
        if existing is not None:
            if existing.action != action or action != "update":
                raise ValueError(f"UAC {kind} '{entity_id}' is already staged as {existing.action}.")
            existing.intents.update(intents or {})
            return
        self._operations[key] = _StagedOperation(
            kind=kind,
            action=action,
            entity_id=entity_id,
            baseline=baseline,
            payload=payload,
            intents=dict(intents or {}),
            expect_absent=expect_absent,
        )

    def _record(self, kind: UacKind, entity_id: str) -> BaseModel | None:
        """Current snapshot record of an entity, used as its conflict baseline.

        ``None`` only for a resource without memberships.
        """
        if kind == "user":
            # Same shape as the full record read at commit time (the snapshot may hold a skeleton).
            self._snapshot.ensure_user_details([entity_id])
            return self._snapshot.get_user_record(entity_id)
        if kind == "role":
            return self._snapshot.get_role_record(entity_id)
        if kind == "permission_template":
            return self._snapshot.get_permission_template_record(entity_id)
        if kind == "domain":
            return self._snapshot.get_domain_record(entity_id)
        return self._snapshot.get_resource_record(entity_id)

    def _resolve_user_id(self, user: UacUser | str) -> str:
        if not isinstance(user, str):
            return user.id
        resolved = self._snapshot.get_user(user) or self._snapshot.find_user_by_name(user)
        if resolved is None:
            raise UacEntityNotFoundError(user, "user")
        return resolved.id

    def _resolve_role_id(self, role: UacRole | str) -> str:
        if not isinstance(role, str):
            return role.id
        resolved = self._snapshot.get_role(role) or self._snapshot.find_role_by_name(role)
        if resolved is None:
            raise UacEntityNotFoundError(role, "role")
        return resolved.id

    def _resolve_template_id(self, template: UacPermissionTemplate | str) -> str:
        if not isinstance(template, str):
            return template.id
        resolved = self._snapshot.get_permission_template(template) or (
            self._snapshot.find_permission_template_by_name(template)
        )
        if resolved is None:
            raise UacEntityNotFoundError(template, "permission_template")
        return resolved.id

    def _resolve_domain_id(self, domain: UacDomain | str) -> str:
        (domain_id,) = self._snapshot.resolve_domain_ids([domain])
        return domain_id

    # --- Internal: conflict check ---

    def _fetch_current(self) -> dict[tuple[UacKind, str], BaseModel]:
        """Batched re-read of every staged existing entity; also refreshes the snapshot's copies."""
        current: dict[tuple[UacKind, str], BaseModel] = {}
        for kind in _KIND_SECTIONS:
            entity_ids = [
                operation.entity_id
                for operation in self._operations.values()
                if operation.kind == kind and operation.action != "add"
            ]
            if not entity_ids:
                continue
            records = self._read(kind, entity_ids)
            self._snapshot.store_records(kind, records, read_ids=entity_ids)
            current.update({(kind, record.id): record for record in records})
        return current

    def _read(self, kind: UacKind, entity_ids: list[str]) -> list[BaseModel]:
        if kind == "user":
            return list(self._api.get_users(detail=True, user_ids=entity_ids))
        if kind == "role":
            return list(self._api.get_roles(entity_ids=entity_ids))
        if kind == "permission_template":
            return list(self._api.get_permission_templates(entity_ids=entity_ids))
        if kind == "domain":
            return list(self._api.get_domains(entity_ids=entity_ids))
        return list(self._api.get_resources(entity_ids=entity_ids))

    def _check_conflicts(self, current: dict[tuple[UacKind, str], BaseModel]) -> None:
        conflicts: list[UacConflict] = []
        for key, operation in self._operations.items():
            if operation.action == "add":
                continue
            record = current.get(key)
            if operation.expect_absent:
                if record is not None:
                    conflicts.append(UacConflict(operation.entity_id, operation.kind, {"__exists__": (False, True)}))
                continue
            if operation.baseline is None:
                continue
            if record is None:
                conflicts.append(UacConflict(operation.entity_id, operation.kind, {"__exists__": (True, False)}))
                continue
            baseline_dump = _conflict_dump(operation.baseline)
            current_dump = _conflict_dump(record)
            if current_dump != baseline_dump:
                diffs = field_diffs(baseline_dump, current_dump)
                conflicts.append(UacConflict(operation.entity_id, operation.kind, diffs))
        if conflicts:
            raise UacCommitConflictError(conflicts)

    # --- Internal: writes ---

    def _write_users(self, current: dict[tuple[UacKind, str], BaseModel]) -> list[UacOperationResult]:
        """One action request per user; a failure does not stop the following users."""
        results: list[UacOperationResult] = []
        for operation in [operation for operation in self._operations.values() if operation.kind == "user"]:
            try:
                if operation.action == "add":
                    self._api.add_user(operation.entity_id, _as_model(operation.payload, UacApiUserWrite))
                    results.append(_applied(operation))
                    continue
                record = _as_model(_current_of(operation, current), UacApiUser)
                if operation.action == "update":
                    payload = UacApiUserWrite.model_validate(operation.intents)
                    self._api.update_user(record.name, record.revision, payload)
                else:
                    self._api.delete_user(record.name, record.revision)
                results.append(_applied(operation))
            except _OPERATION_ERRORS as error:
                results.append(_failed(operation, error))
        return results

    def _write_collection(
        self, kind: UacKind, current: dict[tuple[UacKind, str], BaseModel]
    ) -> list[UacOperationResult]:
        """All operations of one collection in a single strict PATCH."""
        results: list[UacOperationResult] = []
        batch: list[tuple[_StagedOperation, Action]] = []
        for operation in [operation for operation in self._operations.values() if operation.kind == kind]:
            try:
                if kind == "resource":
                    action = _resource_action(operation, current.get((kind, operation.entity_id)))
                    if action is None:
                        # No memberships wanted and none exist: nothing to send.
                        results.append(_applied(operation, changed=False))
                        continue
                else:
                    record = None if operation.action == "add" else _current_of(operation, current)
                    action = _to_patch_action(operation, record)
                batch.append((operation, action))
            except _OPERATION_ERRORS as error:
                results.append(_failed(operation, error))
        if not batch:
            return results

        request = RequestV2Patch(actions=[action for _, action in batch])
        # A one-action batch attributes server errors to its entity (a resource key is known even for add).
        known_id = batch[0][1].action != "add" or kind == "resource"
        single_id = batch[0][0].entity_id if len(batch) == 1 and known_id else None
        try:
            response = self._apply(kind, request, single_id)
        except _OPERATION_ERRORS as error:
            return results + [_failed(operation, error, action=action.action) for operation, action in batch]
        return results + _patch_results(batch, response)

    def _apply(self, kind: UacKind, request: RequestV2Patch, entity_id: str | None) -> ResponseV2Patch:
        if kind == "role":
            return self._api.apply_role_actions(request, entity_id=entity_id)
        if kind == "permission_template":
            return self._api.apply_permission_template_actions(request, entity_id=entity_id)
        if kind == "domain":
            return self._api.apply_domain_actions(request, entity_id=entity_id)
        return self._api.apply_resource_actions(request, entity_id=entity_id)

    # --- Internal: after the writes ---

    def _refresh_snapshot(self, results: list[UacOperationResult]) -> list[Exception]:
        applied = [result for result in results if result.applied]
        entity_ids: dict[UacSection, set[str]] = {}
        removed_ids: dict[UacSection, set[str]] = {}
        for result in applied:
            section = _KIND_SECTIONS[result.kind]
            entity_ids.setdefault(section, set()).add(result.entity_id)
            if result.action == "remove":
                removed_ids.setdefault(section, set()).add(result.entity_id)
        errors = self._snapshot.apply_post_commit(
            set(entity_ids), entity_ids=entity_ids, removed_entity_ids=removed_ids
        )
        for error in errors:
            self._logger.warning("UAC commit: could not refresh the local view after writing: %s", error)
        return errors

    def _settle(self, result: UacCommitResult) -> None:
        """Keep only failed operations staged; give unapplied setter edits back to their objects."""
        failed = {(operation.kind, operation.entity_id) for operation in result.failed}
        for key, operation in list(self._operations.items()):
            if key in failed:
                continue
            if operation.snapshot_backed:
                self._snapshot.unstage(operation.kind, operation.entity_id, operation.intents)
            del self._operations[key]
        self._restage(self._operations.values())

    def _restage(self, operations: Any) -> None:
        for operation in operations:
            if operation.snapshot_backed:
                self._snapshot.restage(operation.kind, operation.entity_id, operation.intents)


class _StagedOperation(InternalModel):
    kind: UacKind
    action: UacAction
    entity_id: str
    baseline: BaseModel | None = None
    payload: BaseModel | None = None
    intents: dict[str, Any] = Field(default_factory=dict)
    snapshot_backed: bool = False
    # Resource without memberships at staging time: a membership created since is a conflict.
    expect_absent: bool = False


# --- Internal: helpers ---

_KIND_SECTIONS: dict[UacKind, UacSection] = {
    "user": "users",
    "role": "roles",
    "permission_template": "permission_templates",
    "domain": "domains",
    "resource": "resources",
}

# Server-maintained or per-user UI state that changes without an administrator edit (login state,
# password timestamps, UI preferences, derived permission info). Comparing it would report false
# conflicts; the staged write never touches it.
_VOLATILE_FIELDS = {"id", "revision", "vid", "auth_state", "app_preferences", "permissions_info", "locale"}

_ModelT = TypeVar("_ModelT", bound=BaseModel)

_OPERATION_ERRORS = (UacError, ApiError, ValidationError, ValueError, OSError, requests.RequestException)


def _as_objects(obj: Editable | Sequence[Editable]) -> list[Editable]:
    if isinstance(obj, Sequence) and not isinstance(obj, str):
        return list(obj)
    return [obj]  # type: ignore[list-item]


def _kind_of(obj: Any) -> UacKind:
    from videoipath_automation_tool.apps.preferences.uac.domain import (
        UacDomain,
        UacPermissionTemplate,
        UacResource,
        UacRole,
        UacUser,
    )

    if isinstance(obj, UacUser):
        return "user"
    if isinstance(obj, UacRole):
        return "role"
    if isinstance(obj, UacPermissionTemplate):
        return "permission_template"
    if isinstance(obj, UacDomain):
        return "domain"
    if isinstance(obj, UacResource):
        return "resource"
    raise TypeError(f"Unsupported UAC update target: {type(obj)!r}")


def _validate_user_intents(intents: dict[str, Any]) -> None:
    UacApiUserWrite.model_validate(intents)


def _conflict_dump(model: BaseModel) -> dict[str, object]:
    return model.model_dump(mode="json", by_alias=True, exclude=_VOLATILE_FIELDS)


def _current_of(operation: _StagedOperation, current: dict[tuple[UacKind, str], BaseModel]) -> BaseModel:
    record = current.get((operation.kind, operation.entity_id))
    if record is None:
        raise UacEntityNotFoundError(operation.entity_id, operation.kind)
    return record


def _to_patch_action(operation: _StagedOperation, current: BaseModel | None) -> Action:
    """PATCH action for a role, template or domain; updates merge the staged fields onto ``current``."""
    if current is None:
        payload = _as_model(operation.payload, _WRITE_MODELS[operation.kind])
        return Action(_action="add", **payload.model_dump(mode="json", by_alias=True, exclude_none=True))

    record = _as_model(current, _RECORD_MODELS[operation.kind])
    if operation.action == "remove":
        return Action(_action="remove", _id=record.id, _rev=record.revision)

    payload: BaseModel
    if isinstance(record, UacApiRole):
        payload = UacApiRoleWrite(
            desc=_merged_description(operation, record.description),
            permissions=operation.intents.get("permissions", record.permissions),
            type=operation.intents.get("type", record.type),
        )
    elif isinstance(record, UacApiPermissionTemplate):
        payload = UacApiPermissionTemplateWrite(
            desc=_merged_description(operation, record.description),
            domainPermissions=operation.intents.get("domainPermissions", record.domain_permissions),
        )
    else:
        payload = UacApiDomainWrite(desc=_merged_description(operation, _as_model(record, UacApiDomain).description))
    values = payload.model_dump(mode="json", by_alias=True, exclude_none=True)
    return Action(_action="update", **{**values, "_id": record.id, "_rev": record.revision})


def _resource_action(operation: _StagedOperation, current: BaseModel | None) -> Action | None:
    """Membership action that gives the resource the staged domains (``None``: nothing to send).

    The server rejects an empty domain set, so "no domains" removes the membership item.
    """
    domains = list(operation.intents.get("domains", []))
    if current is None:
        return Action(_action="add", _id=operation.entity_id, domains=domains) if domains else None
    record = _as_model(current, UacApiResource)
    if not domains:
        return Action(_action="remove", _id=record.id, _rev=record.revision)
    return Action(_action="update", _id=record.id, _rev=record.revision, domains=domains)


def _merged_description(operation: _StagedOperation, description: UacDescription) -> UacDescription:
    return UacDescription(
        label=operation.intents.get("name", description.label),
        desc=operation.intents.get("description", description.description),
    )


def _patch_results(batch: list[tuple[_StagedOperation, Action]], response: ResponseV2Patch) -> list[UacOperationResult]:
    by_index = {
        int(item.actionRef.get("idx", -1)): item for item in response.result.items if isinstance(item.actionRef, dict)
    }
    results: list[UacOperationResult] = []
    for index, (operation, action) in enumerate(batch):
        item = by_index.get(index)
        if item is None:
            error = UacRequestError(f"The server returned no result for {operation.kind} '{operation.entity_id}'.")
            results.append(_failed(operation, error, action=action.action))
        elif item.res in _CHANGED_RESULTS:
            results.append(
                _applied(operation, revision=item.rev, entity_id=item.id, changed=True, action=action.action)
            )
        elif item.res.startswith("ignored"):
            # The server accepted the action but nothing differed (as SecurityAPI treats it).
            results.append(
                _applied(operation, revision=item.rev, entity_id=item.id, changed=False, action=action.action)
            )
        else:
            message = item.msg or f"The server answered '{item.res}' for {operation.kind} '{operation.entity_id}'."
            results.append(_failed(operation, UacRequestError(message), action=action.action))
    return results


_CHANGED_RESULTS = {"added", "updated", "removed"}

_WRITE_MODELS: dict[UacKind, type[BaseModel]] = {
    "role": UacApiRoleWrite,
    "permission_template": UacApiPermissionTemplateWrite,
    "domain": UacApiDomainWrite,
}
_RECORD_MODELS: dict[UacKind, type[BaseModel]] = {
    "role": UacApiRole,
    "permission_template": UacApiPermissionTemplate,
    "domain": UacApiDomain,
}


def _applied(
    operation: _StagedOperation,
    *,
    revision: str | None = None,
    entity_id: str | None = None,
    changed: bool = True,
    action: UacAction | None = None,
) -> UacOperationResult:
    return UacOperationResult(
        kind=operation.kind,
        action=action or operation.action,
        entity_id=entity_id or operation.entity_id,
        applied=True,
        changed=changed,
        revision=revision or None,
    )


def _failed(operation: _StagedOperation, error: Exception, *, action: UacAction | None = None) -> UacOperationResult:
    return UacOperationResult(
        kind=operation.kind,
        action=action or operation.action,
        entity_id=operation.entity_id,
        applied=False,
        message=str(error),
        error=error,
    )


def _as_model(value: BaseModel | None, expected: type[_ModelT]) -> _ModelT:
    if not isinstance(value, expected):
        raise UacRequestError(f"Expected a staged {expected.__name__}, got {type(value).__name__}.")
    return value


__all__ = [
    "UacCommitResult",
    "UacOperationResult",
    "UacTransaction",
]
