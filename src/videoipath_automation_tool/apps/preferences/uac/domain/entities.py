from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import Field

from videoipath_automation_tool.apps.preferences.uac.model import (
    UacApiDomain,
    UacApiLdapServer,
    UacApiPasswordPolicy,
    UacApiPermissionTemplate,
    UacApiResource,
    UacApiResourceType,
    UacApiRole,
    UacApiUser,
    UacAuthMethod,
    UacAuthState,
    UacDescription,
    UacDomainPermissions,
    UacLdapSelection,
    UacRolePermissions,
    UacRoleType,
    UacUserPermissions,
)
from videoipath_automation_tool.apps.preferences.uac.model.common import UacEditableModel
from videoipath_automation_tool.apps.preferences.uac.snapshot import UacSnapshot
from videoipath_automation_tool.utils.cross_app_models import FrozenModel
from videoipath_automation_tool.utils.cross_app_utils import format_repr


class UacUser(UacEditableModel):
    """Editable user view whose property setters stage changes on the snapshot."""

    snapshot: UacSnapshot = Field(exclude=True, repr=False)
    id: str

    @property
    def _edit_kind(self) -> Literal["user"]:
        return "user"

    @property
    def record(self) -> UacApiUser:
        return self.snapshot.get_user_record(self.id)

    @property
    def name(self) -> str:
        return self.record.name

    @property
    def revision(self) -> str:
        return self.record.revision

    @property
    def vid(self) -> str | None:
        return self.record.vid

    @property
    def active(self) -> bool:
        return self._staged_or("active", lambda: self.record.active)

    @active.setter
    def active(self, value: bool) -> None:
        self._stage("active", value)

    @property
    def auth_method(self) -> UacAuthMethod:
        return self._staged_or("authMethod", lambda: self.record.auth_method)

    @auth_method.setter
    def auth_method(self, value: UacAuthMethod) -> None:
        self._stage("authMethod", value)

    @property
    def auth_state(self) -> UacAuthState:
        return self.record.auth_state

    @property
    def description(self) -> str:
        return self._staged_or("description", lambda: self.record.description)

    @description.setter
    def description(self, value: str) -> None:
        self._stage("description", value)

    @property
    def email(self) -> str:
        return self._staged_or("email", lambda: self.record.email)

    @email.setter
    def email(self, value: str) -> None:
        self._stage("email", value)

    @property
    def full_name(self) -> str:
        return self._staged_or("fullName", lambda: self.record.full_name)

    @full_name.setter
    def full_name(self, value: str) -> None:
        self._stage("fullName", value)

    @property
    def home_domain(self) -> str:
        return self._staged_or("homeDomain", lambda: self.record.home_domain)

    @home_domain.setter
    def home_domain(self, value: str) -> None:
        self._stage("homeDomain", value)

    @property
    def is_admin(self) -> bool:
        return self._staged_or("isAdmin", lambda: self.record.is_admin)

    @is_admin.setter
    def is_admin(self, value: bool) -> None:
        self._stage("isAdmin", value)

    @property
    def ldap_servers(self) -> UacLdapSelection:
        return self._staged_or(
            "ldapServers",
            lambda: self.record.ldap_servers,
            adapt=lambda value: value.model_copy(deep=True),
        )

    @ldap_servers.setter
    def ldap_servers(self, value: UacLdapSelection) -> None:
        self._stage("ldapServers", value.model_copy(deep=True))

    @property
    def no_session(self) -> bool:
        return self._staged_or("noSession", lambda: self.record.no_session)

    @no_session.setter
    def no_session(self, value: bool) -> None:
        self._stage("noSession", value)

    @property
    def organization(self) -> str:
        return self._staged_or("organization", lambda: self.record.organization)

    @organization.setter
    def organization(self, value: str) -> None:
        self._stage("organization", value)

    @property
    def phone(self) -> str:
        return self._staged_or("phone", lambda: self.record.phone)

    @phone.setter
    def phone(self, value: str) -> None:
        self._stage("phone", value)

    @property
    def password(self) -> None:
        """User passwords are write-only."""
        return None

    @password.setter
    def password(self, value: str) -> None:
        self._stage("password", value)

    @property
    def permissions(self) -> UacUserPermissions:
        return self._staged_or(
            "permissions",
            lambda: self.record.permissions,
            adapt=lambda value: value.model_copy(deep=True),
        )

    @permissions.setter
    def permissions(self, value: UacUserPermissions) -> None:
        self._stage("permissions", value.model_copy(deep=True))

    @property
    def locale(self) -> str:
        return self.record.locale

    @property
    def permissions_info(self) -> dict[str, Any]:
        return self.record.permissions_info

    @property
    def app_preferences(self) -> dict[str, Any]:
        return self.record.app_preferences

    def __repr__(self) -> str:
        return format_repr(self, id=self.id, name=self.name, active=self.active)

    __str__ = __repr__


class UacRole(UacEditableModel):
    """Editable domain-role view."""

    snapshot: UacSnapshot = Field(exclude=True, repr=False)
    id: str

    @property
    def _edit_kind(self) -> Literal["role"]:
        return "role"

    @property
    def record(self) -> UacApiRole:
        return self.snapshot.get_role_record(self.id)

    @property
    def revision(self) -> str:
        return self.record.revision

    @property
    def descriptor(self) -> UacDescription:
        return self.record.description

    @property
    def name(self) -> str:
        return self._staged_or("name", lambda: self.descriptor.label)

    @name.setter
    def name(self, value: str) -> None:
        self._stage("name", value)

    @property
    def description(self) -> str:
        return self._staged_or("description", lambda: self.descriptor.description)

    @description.setter
    def description(self, value: str) -> None:
        self._stage("description", value)

    @property
    def permissions(self) -> UacRolePermissions:
        return self._staged_or(
            "permissions",
            lambda: self.record.permissions,
            adapt=lambda value: value.model_copy(deep=True),
        )

    @permissions.setter
    def permissions(self, value: UacRolePermissions) -> None:
        self._stage("permissions", value.model_copy(deep=True))

    @property
    def type(self) -> str:
        return self._staged_or("type", lambda: self.record.type)

    @type.setter
    def type(self, value: str) -> None:
        self._stage("type", value)

    def __repr__(self) -> str:
        return format_repr(self, id=self.id, name=self.name, type=self.type)

    __str__ = __repr__


class UacPermissionTemplate(UacEditableModel):
    """Editable permission-template view."""

    snapshot: UacSnapshot = Field(exclude=True, repr=False)
    id: str

    @property
    def _edit_kind(self) -> Literal["permission_template"]:
        return "permission_template"

    @property
    def record(self) -> UacApiPermissionTemplate:
        return self.snapshot.get_permission_template_record(self.id)

    @property
    def revision(self) -> str:
        return self.record.revision

    @property
    def descriptor(self) -> UacDescription:
        return self.record.description

    @property
    def name(self) -> str:
        return self._staged_or("name", lambda: self.descriptor.label)

    @name.setter
    def name(self, value: str) -> None:
        self._stage("name", value)

    @property
    def description(self) -> str:
        return self._staged_or("description", lambda: self.descriptor.description)

    @description.setter
    def description(self, value: str) -> None:
        self._stage("description", value)

    @property
    def domain_permissions(self) -> UacDomainPermissions:
        return self._staged_or(
            "domainPermissions",
            lambda: self.record.domain_permissions,
            adapt=lambda value: value.model_copy(deep=True),
        )

    @domain_permissions.setter
    def domain_permissions(self, value: UacDomainPermissions) -> None:
        self._stage("domainPermissions", value.model_copy(deep=True))

    def __repr__(self) -> str:
        return format_repr(self, id=self.id, name=self.name)

    __str__ = __repr__


class UacDomain(UacEditableModel):
    """Editable security-domain view (Settings > User and Access Control > Domains)."""

    snapshot: UacSnapshot = Field(exclude=True, repr=False)
    id: str

    @property
    def _edit_kind(self) -> Literal["domain"]:
        return "domain"

    @property
    def record(self) -> UacApiDomain:
        return self.snapshot.get_domain_record(self.id)

    @property
    def revision(self) -> str:
        return self.record.revision

    @property
    def descriptor(self) -> UacDescription:
        return self.record.description

    @property
    def name(self) -> str:
        return self._staged_or("name", lambda: self.descriptor.label)

    @name.setter
    def name(self, value: str) -> None:
        self._stage("name", value)

    @property
    def description(self) -> str:
        return self._staged_or("description", lambda: self.descriptor.description)

    @description.setter
    def description(self, value: str) -> None:
        self._stage("description", value)

    def __repr__(self) -> str:
        return format_repr(self, id=self.id, name=self.name)

    __str__ = __repr__


class UacResource(UacEditableModel):
    """Domain memberships of one resource (Settings > User and Access Control > Resources).

    ``id`` is the membership key ``<resource type>:<resource id>``, e.g. ``device:device1``. A
    resource without memberships has ``domains == []`` and no ``revision``. Assigning domains to it
    creates its membership; assigning ``[]`` removes the membership (the server rejects an empty set).

    ``domains`` holds domain ids. The setter and :meth:`add_domains` / :meth:`remove_domains` also
    take domain objects or names.
    """

    snapshot: UacSnapshot = Field(exclude=True, repr=False)
    id: str

    @property
    def _edit_kind(self) -> Literal["resource"]:
        return "resource"

    @property
    def record(self) -> UacApiResource | None:
        return self.snapshot.get_resource_record(self.id)

    @property
    def resource_type(self) -> str:
        return self.id.split(":", 1)[0]

    @property
    def resource_id(self) -> str:
        return self.id.split(":", 1)[1]

    @property
    def revision(self) -> str | None:
        record = self.record
        return record.revision if record is not None else None

    @property
    def domains(self) -> list[str]:
        return self._staged_or("domains", self._record_domains, adapt=list)

    @domains.setter
    def domains(self, value: Sequence[UacDomain | str]) -> None:
        self._stage("domains", self.snapshot.resolve_domain_ids(value))

    @property
    def domain_names(self) -> list[str]:
        return self.snapshot.get_domain_names(self.domains)

    def add_domains(self, domains: Sequence[UacDomain | str]) -> None:
        """Stage the resource as a member of ``domains`` in addition to its current ones."""
        self.domains = [*self.domains, *self.snapshot.resolve_domain_ids(domains)]

    def remove_domains(self, domains: Sequence[UacDomain | str]) -> None:
        """Stage the removal of ``domains``; removing the last domain removes the membership."""
        removed = set(self.snapshot.resolve_domain_ids(domains))
        self.domains = [domain_id for domain_id in self.domains if domain_id not in removed]

    def _record_domains(self) -> list[str]:
        record = self.record
        return list(record.domains) if record is not None else []

    def __repr__(self) -> str:
        return format_repr(self, id=self.id, domains=self.domains)

    __str__ = __repr__


class UacLdapServer(FrozenModel):
    id: str
    name: str
    host: str
    port: int
    base_dn: str
    account: str
    authentication: str
    encryption: bool
    key_attribute: str

    @classmethod
    def from_api(cls, record: UacApiLdapServer) -> UacLdapServer:
        return cls.model_validate(
            {
                "id": record.id,
                "name": record.name,
                "host": record.host,
                "port": record.port,
                "base_dn": record.base_dn,
                "account": record.account,
                "authentication": record.authentication,
                "encryption": record.encryption,
                "key_attribute": record.key_attribute,
            }
        )

    def __repr__(self) -> str:
        return format_repr(self, id=self.id, name=self.name, host=self.host, port=self.port)

    __str__ = __repr__


class UacPasswordPolicy(UacApiPasswordPolicy):
    """Stable public view of the server password policy."""


class UacResourceType(FrozenModel):
    """A resource type of this server's permission catalog, e.g. ``device`` ("Device Driver").

    Role permissions are keyed by ``id`` and may grant the ``verbs`` listed here. The catalog differs
    between VideoIPath versions; ``role_type`` tells which role can hold this type.
    """

    id: str
    name: str
    description: str
    category: str
    category_name: str
    domain_mode: str
    verbs: tuple[str, ...]

    @property
    def role_type(self) -> UacRoleType | None:
        """``domainRole`` or ``globalRole``; ``None`` for a fixed type, which no role can hold."""
        return _ROLE_TYPE_BY_DOMAIN_MODE.get(self.domain_mode)

    @classmethod
    def from_api(cls, record: UacApiResourceType, *, category_name: str = "") -> UacResourceType:
        verbs = sorted(record.props.security.verbs.items(), key=lambda item: (item[1].sort_order, item[0]))
        return cls(
            id=record.id,
            name=record.description.label or record.id,
            description=record.description.description,
            category=record.props.category,
            category_name=category_name or record.props.category,
            domain_mode=record.props.security.domain_mode,
            verbs=tuple(verb for verb, _ in verbs),
        )

    def __repr__(self) -> str:
        return format_repr(self, id=self.id, name=self.name, role_type=self.role_type, verbs=list(self.verbs))

    __str__ = __repr__


# --- Internal ---

# The VideoIPath UI offers types of these domain modes in the role editor ("fixed" types: none).
_ROLE_TYPE_BY_DOMAIN_MODE: dict[str, UacRoleType] = {
    "normal": "domainRole",
    "domainAutomatic": "domainRole",
    "global": "globalRole",
}


__all__ = [
    "UacDomain",
    "UacLdapServer",
    "UacPasswordPolicy",
    "UacPermissionTemplate",
    "UacResource",
    "UacResourceType",
    "UacRole",
    "UacUser",
]
