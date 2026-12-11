"""Lazy, section-wise UAC state with read-your-writes staging for editable domain objects."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

import requests
from pydantic import ValidationError

from videoipath_automation_tool.apps.preferences.uac.errors import (
    UacEntityNotFoundError,
    UacError,
    UacPendingEditsError,
)
from videoipath_automation_tool.apps.preferences.uac.model import (
    UacApiLdapServer,
    UacApiPermissionTemplate,
    UacApiRole,
    UacApiUser,
    UacKind,
)
from videoipath_automation_tool.apps.preferences.uac.model.common import _STAGED_MISSING
from videoipath_automation_tool.connector.errors import ApiError
from videoipath_automation_tool.utils.cross_app_utils import format_repr

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.preferences.uac.api import UacAPI
    from videoipath_automation_tool.apps.preferences.uac.domain import (
        UacLdapServer,
        UacPasswordPolicy,
        UacPermissionTemplate,
        UacRole,
        UacUser,
    )

UacSection = Literal["users", "roles", "permission_templates", "ldap_servers", "password_policy"]


class UacSnapshot:
    """Lazy UAC state with read-your-writes staging for editable domain objects.

    Sections load on first access and stay cached until :meth:`refresh`. Users load as a skeleton
    projection; a user's full record is fetched before it is staged for update or removal, so the
    commit-time conflict check compares records of the same shape (see :meth:`ensure_user_details`).
    """

    def __init__(self, fetcher: UacAPI) -> None:
        self._fetcher = fetcher
        self._lock = threading.RLock()
        self._created_at = datetime.now(UTC)
        self._loaded: dict[UacSection, bool] = dict.fromkeys(_SECTIONS, False)
        self._stale_sections: set[UacSection] = set()
        self._fetched_at: dict[UacSection, datetime] = {}
        self._user_detail_loaded = False
        self._detailed_user_ids: set[str] = set()
        self._users: dict[str, UacApiUser] = {}
        self._roles: dict[str, UacApiRole] = {}
        self._permission_templates: dict[str, UacApiPermissionTemplate] = {}
        self._ldap_servers: list[UacApiLdapServer] = []
        self._password_policy: UacPasswordPolicy | None = None
        self._user_cache: dict[str, UacUser] = {}
        self._role_cache: dict[str, UacRole] = {}
        self._template_cache: dict[str, UacPermissionTemplate] = {}
        self._pending_edits: dict[tuple[str, str], dict[str, Any]] = {}

    @property
    def created_at(self) -> datetime:
        return self._created_at

    def fetched_at(self, section: UacSection) -> datetime | None:
        return self._fetched_at.get(section)

    def refresh(self, section: UacSection | None = None, *, discard_pending: bool = False) -> None:
        """Reload one section, or every section loaded so far.

        Raises:
            UacPendingEditsError: setter edits are staged for the refreshed section(s) and
                ``discard_pending`` is ``False``. Commit them with ``update()`` first, or pass
                ``discard_pending=True`` to drop them.
        """
        sections = [section] if section is not None else [name for name in _SECTIONS if self._loaded[name]]
        kinds = {_SECTION_KINDS[name] for name in sections if name in _SECTION_KINDS}
        with self._lock:
            pending = [key for key in self._pending_edits if key[0] in kinds]
            if pending and not discard_pending:
                raise UacPendingEditsError(pending)
            for key in pending:
                self._pending_edits.pop(key, None)

        for name in sections:
            try:
                _REFRESHERS[name](self)
            except _REFRESH_ERRORS:
                self._stale_sections.add(name)
                raise

    def apply_post_commit(
        self,
        sections: set[UacSection],
        *,
        entity_ids: dict[UacSection, set[str]] | None = None,
        removed_entity_ids: dict[UacSection, set[str]] | None = None,
    ) -> list[Exception]:
        """Best-effort refresh after confirmed writes; failed sections self-heal lazily."""
        errors: list[Exception] = []
        for section in _SECTIONS:
            if section not in sections:
                continue
            try:
                scoped_ids = (entity_ids or {}).get(section)
                if scoped_ids:
                    self._refresh_section_by_id(section, scoped_ids, (removed_entity_ids or {}).get(section, set()))
                else:
                    _REFRESHERS[section](self)
            except _REFRESH_ERRORS as error:
                self._stale_sections.add(section)
                errors.append(error)
        return errors

    # --- Users ---

    @property
    def users(self) -> list[UacUser]:
        return self.get_users()

    def get_users(self, *, detail: bool = False) -> list[UacUser]:
        if detail and not self._user_detail_loaded:
            self._user_detail_loaded = True
            self._refresh_users()
        self._ensure_users()
        return [self._wrap_user(user_id) for user_id in self._users]

    def get_user(self, user_id: str) -> UacUser | None:
        self._ensure_users()
        return self._wrap_user(user_id) if user_id in self._users else None

    def get_user_record(self, user_id: str) -> UacApiUser:
        self._ensure_users()
        try:
            return self._users[user_id]
        except KeyError as error:
            raise UacEntityNotFoundError(user_id, "user") from error

    def find_user_by_name(self, name: str) -> UacUser | None:
        self._ensure_users()
        user_id = next((record.id for record in self._users.values() if record.name == name), None)
        return self._wrap_user(user_id) if user_id is not None else None

    def ensure_user_details(self, user_ids: Iterable[str]) -> None:
        """Replace skeleton records of ``user_ids`` with full records, in one batched read.

        Conflict baselines must have the same shape as the full records read at commit time.
        Users already held in full are not read again.
        """
        self._ensure_users()
        with self._lock:
            missing = [user_id for user_id in dict.fromkeys(user_ids) if user_id not in self._detailed_user_ids]
            if not missing:
                return
            records = self._fetcher.get_users(detail=True, user_ids=missing)
            self._users.update({record.id: record for record in records})
            self._detailed_user_ids.update(record.id for record in records)

    # --- Roles ---

    @property
    def roles(self) -> list[UacRole]:
        return self.get_roles()

    def get_roles(self) -> list[UacRole]:
        self._ensure_roles()
        return [self._wrap_role(role_id) for role_id in self._roles]

    def get_role(self, role_id: str) -> UacRole | None:
        self._ensure_roles()
        return self._wrap_role(role_id) if role_id in self._roles else None

    def get_role_record(self, role_id: str) -> UacApiRole:
        self._ensure_roles()
        try:
            return self._roles[role_id]
        except KeyError as error:
            raise UacEntityNotFoundError(role_id, "role") from error

    def find_role_by_name(self, name: str) -> UacRole | None:
        self._ensure_roles()
        role_id = next((record.id for record in self._roles.values() if record.description.label == name), None)
        return self._wrap_role(role_id) if role_id is not None else None

    # --- Permission templates ---

    @property
    def permission_templates(self) -> list[UacPermissionTemplate]:
        return self.get_permission_templates()

    def get_permission_templates(self) -> list[UacPermissionTemplate]:
        self._ensure_permission_templates()
        return [self._wrap_template(template_id) for template_id in self._permission_templates]

    def get_permission_template(self, template_id: str) -> UacPermissionTemplate | None:
        self._ensure_permission_templates()
        return self._wrap_template(template_id) if template_id in self._permission_templates else None

    def get_permission_template_record(self, template_id: str) -> UacApiPermissionTemplate:
        self._ensure_permission_templates()
        try:
            return self._permission_templates[template_id]
        except KeyError as error:
            raise UacEntityNotFoundError(template_id, "permission_template") from error

    def find_permission_template_by_name(self, name: str) -> UacPermissionTemplate | None:
        self._ensure_permission_templates()
        template_id = next(
            (record.id for record in self._permission_templates.values() if record.description.label == name),
            None,
        )
        return self._wrap_template(template_id) if template_id is not None else None

    # --- Read-only configuration ---

    @property
    def ldap_servers(self) -> list[UacLdapServer]:
        return self.get_ldap_servers()

    def get_ldap_servers(self) -> list[UacLdapServer]:
        from videoipath_automation_tool.apps.preferences.uac.domain import UacLdapServer

        self._ensure_ldap_servers()
        return [UacLdapServer.from_api(record) for record in self._ldap_servers]

    @property
    def password_policy(self) -> UacPasswordPolicy:
        return self.get_password_policy()

    def get_password_policy(self) -> UacPasswordPolicy:
        self._ensure_password_policy()
        if self._password_policy is None:
            raise UacEntityNotFoundError("passwordPolicy", "configuration")
        return self._password_policy

    def __repr__(self) -> str:
        return format_repr(
            self,
            users=len(self._users),
            roles=len(self._roles),
            permission_templates=len(self._permission_templates),
            pending=len(self._pending_edits) or None,
        )

    __str__ = __repr__

    # --- Pending domain-object edits (setters -> update()) ---

    def stage_edit(self, kind: UacKind, entity_id: str, field: str, value: Any) -> None:
        with self._lock:
            self._pending_edits.setdefault((kind, entity_id), {})[field] = value

    def get_staged_edits(self, kind: UacKind, entity_id: str) -> dict[str, Any]:
        with self._lock:
            return dict(self._pending_edits.get((kind, entity_id), {}))

    def get_staged_value(self, kind: UacKind, entity_id: str, field: str) -> Any:
        with self._lock:
            edits = self._pending_edits.get((kind, entity_id))
            if edits is None or field not in edits:
                return _STAGED_MISSING
            return edits[field]

    @property
    def pending_keys(self) -> list[tuple[str, str]]:
        """``(kind, entity_id)`` of every object with staged setter edits."""
        with self._lock:
            return list(self._pending_edits)

    def clear_staged(self, *, kind: UacKind | None = None, entity_id: str | None = None) -> None:
        with self._lock:
            for key in list(self._pending_edits):
                current_kind, current_id = key
                if kind is not None and current_kind != kind:
                    continue
                if entity_id is not None and current_id != entity_id:
                    continue
                self._pending_edits.pop(key, None)

    def restage(self, kind: UacKind, entity_id: str, intents: dict[str, Any]) -> None:
        """Put intents of a failed commit back; fields edited again since then keep the newer value."""
        with self._lock:
            edits = self._pending_edits.setdefault((kind, entity_id), {})
            for field, value in intents.items():
                edits.setdefault(field, value)

    def unstage(self, kind: UacKind, entity_id: str, intents: dict[str, Any]) -> None:
        """Drop staged fields that a commit applied, unless they were edited again since."""
        with self._lock:
            edits = self._pending_edits.get((kind, entity_id))
            if edits is None:
                return
            for field, value in intents.items():
                if field in edits and edits[field] == value:
                    del edits[field]
            if not edits:
                del self._pending_edits[(kind, entity_id)]

    def store_records(
        self, kind: UacKind, records: Iterable[UacApiUser | UacApiRole | UacApiPermissionTemplate]
    ) -> None:
        """Cache records just read from the server (full records for users)."""
        with self._lock:
            for record in records:
                if isinstance(record, UacApiUser) and kind == "user":
                    self._users[record.id] = record
                    self._detailed_user_ids.add(record.id)
                elif isinstance(record, UacApiRole) and kind == "role":
                    self._roles[record.id] = record
                elif isinstance(record, UacApiPermissionTemplate) and kind == "permission_template":
                    self._permission_templates[record.id] = record
                else:
                    raise TypeError(f"Cannot store {type(record).__name__} as UAC {kind}.")

    # --- Internal ---

    def _ensure_users(self) -> None:
        if not self._loaded["users"]:
            self._refresh_users()
        elif "users" in self._stale_sections:
            self._try_refresh("users")

    def _refresh_users(self) -> None:
        with self._lock:
            records = self._fetcher.get_users(detail=self._user_detail_loaded)
            self._users = {record.id: record for record in records}
            self._detailed_user_ids = set(self._users) if self._user_detail_loaded else set()
            self._drop_wrappers(self._user_cache, self._users)
            self._mark_loaded("users")

    def _refresh_section_by_id(
        self,
        section: UacSection,
        entity_ids: set[str],
        removed_entity_ids: set[str],
    ) -> None:
        with self._lock:
            retained_ids = sorted(entity_ids - removed_entity_ids)
            if section == "users":
                store: dict[str, Any] = self._users
                if retained_ids:
                    records = self._fetcher.get_users(detail=True, user_ids=retained_ids)
                    self._users.update({record.id: record for record in records})
                    self._detailed_user_ids.update(record.id for record in records)
            elif section == "roles":
                store = self._roles
                if retained_ids:
                    self._roles.update({r.id: r for r in self._fetcher.get_roles(entity_ids=retained_ids)})
            elif section == "permission_templates":
                store = self._permission_templates
                if retained_ids:
                    templates = self._fetcher.get_permission_templates(entity_ids=retained_ids)
                    self._permission_templates.update({template.id: template for template in templates})
            else:
                raise ValueError(f"UAC section '{section}' does not support scoped refresh.")
            for entity_id in removed_entity_ids:
                store.pop(entity_id, None)
            self._mark_loaded(section)

    def _ensure_roles(self) -> None:
        if not self._loaded["roles"]:
            self._refresh_roles()
        elif "roles" in self._stale_sections:
            self._try_refresh("roles")

    def _refresh_roles(self) -> None:
        with self._lock:
            self._roles = {record.id: record for record in self._fetcher.get_roles()}
            self._drop_wrappers(self._role_cache, self._roles)
            self._mark_loaded("roles")

    def _ensure_permission_templates(self) -> None:
        if not self._loaded["permission_templates"]:
            self._refresh_permission_templates()
        elif "permission_templates" in self._stale_sections:
            self._try_refresh("permission_templates")

    def _refresh_permission_templates(self) -> None:
        with self._lock:
            self._permission_templates = {record.id: record for record in self._fetcher.get_permission_templates()}
            self._drop_wrappers(self._template_cache, self._permission_templates)
            self._mark_loaded("permission_templates")

    def _ensure_ldap_servers(self) -> None:
        if not self._loaded["ldap_servers"]:
            self._refresh_ldap_servers()
        elif "ldap_servers" in self._stale_sections:
            self._try_refresh("ldap_servers")

    def _refresh_ldap_servers(self) -> None:
        with self._lock:
            self._ldap_servers = self._fetcher.get_ldap_servers()
            self._mark_loaded("ldap_servers")

    def _ensure_password_policy(self) -> None:
        if not self._loaded["password_policy"]:
            self._refresh_password_policy()
        elif "password_policy" in self._stale_sections:
            self._try_refresh("password_policy")

    def _refresh_password_policy(self) -> None:
        from videoipath_automation_tool.apps.preferences.uac.domain import UacPasswordPolicy

        with self._lock:
            self._password_policy = UacPasswordPolicy.model_validate(
                self._fetcher.get_password_policy().model_dump(mode="json", by_alias=True)
            )
            self._mark_loaded("password_policy")

    def _mark_loaded(self, section: UacSection) -> None:
        self._loaded[section] = True
        self._stale_sections.discard(section)
        self._fetched_at[section] = datetime.now(UTC)

    def _try_refresh(self, section: UacSection) -> None:
        try:
            _REFRESHERS[section](self)
        except _REFRESH_ERRORS as error:
            self._stale_sections.add(section)
            _logger.warning("UAC snapshot: lazy refresh of stale %s section failed: %s", section, error)

    @staticmethod
    def _drop_wrappers(cache: dict[str, Any], records: dict[str, Any]) -> None:
        """Forget views of entities that no longer exist; views of the others stay identical."""
        for entity_id in [entity_id for entity_id in cache if entity_id not in records]:
            del cache[entity_id]

    def _wrap_user(self, user_id: str) -> UacUser:
        from videoipath_automation_tool.apps.preferences.uac.domain import UacUser

        view = self._user_cache.get(user_id)
        if view is None:
            view = self._user_cache[user_id] = UacUser(snapshot=self, id=user_id)
        return view

    def _wrap_role(self, role_id: str) -> UacRole:
        from videoipath_automation_tool.apps.preferences.uac.domain import UacRole

        view = self._role_cache.get(role_id)
        if view is None:
            view = self._role_cache[role_id] = UacRole(snapshot=self, id=role_id)
        return view

    def _wrap_template(self, template_id: str) -> UacPermissionTemplate:
        from videoipath_automation_tool.apps.preferences.uac.domain import UacPermissionTemplate

        view = self._template_cache.get(template_id)
        if view is None:
            view = self._template_cache[template_id] = UacPermissionTemplate(snapshot=self, id=template_id)
        return view


_SECTIONS: tuple[UacSection, ...] = ("users", "roles", "permission_templates", "ldap_servers", "password_policy")
_SECTION_KINDS: dict[UacSection, UacKind] = {
    "users": "user",
    "roles": "role",
    "permission_templates": "permission_template",
}
_REFRESHERS = {
    "users": UacSnapshot._refresh_users,
    "roles": UacSnapshot._refresh_roles,
    "permission_templates": UacSnapshot._refresh_permission_templates,
    "ldap_servers": UacSnapshot._refresh_ldap_servers,
    "password_policy": UacSnapshot._refresh_password_policy,
}
_REFRESH_ERRORS = (UacError, ApiError, ValidationError, OSError, ValueError, requests.RequestException)
_logger = logging.getLogger("videoipath_automation_tool_uac_snapshot")


__all__ = ["UacSection", "UacSnapshot"]
