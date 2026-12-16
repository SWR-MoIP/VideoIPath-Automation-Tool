from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from pydantic import Field, model_serializer

from videoipath_automation_tool.utils.cross_app_models import ApiBaseModel, InternalModel

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.preferences.uac.snapshot import UacSnapshot

_T = TypeVar("_T")
_STAGED_MISSING = object()

# Editable UAC entity kinds: the "User and Access Control" settings of VideoIPath 2025 and later.
# "resource" is the domain membership of one resource (device, profile, ...).
UacKind = Literal["user", "role", "permission_template", "domain", "resource"]
UacAction = Literal["add", "update", "remove"]


class UacApiBaseModel(ApiBaseModel):
    """Base for UAC wire models."""


class UacEditableModel(InternalModel, ABC):
    """Mutable UAC domain view whose setters stage field-level update intents."""

    snapshot: UacSnapshot

    @property
    @abstractmethod
    def _edit_kind(self) -> UacKind:
        """Snapshot staging namespace for this entity."""

    def _stage(self, field: str, value: Any) -> None:
        self.snapshot.stage_edit(self._edit_kind, self.id, field, value)

    def _staged(self, field: str) -> Any:
        return self.snapshot.get_staged_value(self._edit_kind, self.id, field)

    def _staged_or(
        self,
        field: str,
        fallback: Callable[[], _T],
        *,
        adapt: Callable[[Any], _T] | None = None,
    ) -> _T:
        # ``adapt`` copies mutable values, staged or read: changing a returned object in place must not
        # change the snapshot's record (it is the conflict baseline) or the staged edit.
        staged = self._staged(field)
        value = staged if staged is not _STAGED_MISSING else fallback()
        return adapt(value) if adapt is not None else value


class UacDescription(UacApiBaseModel):
    label: str = ""
    description: str = Field(default="", alias="desc")


class UacPermissionAssignment(UacApiBaseModel):
    role_ids: list[str] = Field(default_factory=list, alias="roleIds")
    direct: Any | None = None


class UacDomainPermissions(UacApiBaseModel):
    global_: UacPermissionAssignment = Field(default_factory=UacPermissionAssignment, alias="global")
    home: UacPermissionAssignment = Field(default_factory=UacPermissionAssignment)
    specific: dict[str, UacPermissionAssignment] = Field(default_factory=dict)


class UacPermissionRule(UacApiBaseModel):
    """Verbs a role grants on one resource type (``uac.resource_types`` lists the valid ones).

    VideoIPath 2026 adds ``inheritMode`` (``"any"`` when not sent); earlier versions drop it. It is
    kept as an extra field and sent back unchanged.
    """

    verbs: list[str] = Field(default_factory=list)
    inherited: list[str] = Field(default_factory=list)


class UacRolePermissions(UacApiBaseModel):
    by_resource_type: dict[str, UacPermissionRule] = Field(default_factory=dict, alias="byResourceType")


class UacAdhocPermissions(UacApiBaseModel):
    type: Literal["adhoc"] = "adhoc"
    permissions: UacDomainPermissions = Field(default_factory=UacDomainPermissions)

    @model_serializer
    def _serialize_complete(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "permissions": self.permissions.model_dump(mode="json", by_alias=True),
        }


class UacTemplatePermissions(UacApiBaseModel):
    type: Literal["template"] = "template"
    template_id: str = Field(alias="templateId")

    @model_serializer
    def _serialize_complete(self) -> dict[str, Any]:
        return {"type": self.type, "templateId": self.template_id}


UacUserPermissions = UacAdhocPermissions | UacTemplatePermissions


__all__ = [
    "UacAction",
    "UacAdhocPermissions",
    "UacApiBaseModel",
    "UacDescription",
    "UacDomainPermissions",
    "UacKind",
    "UacPermissionAssignment",
    "UacPermissionRule",
    "UacRolePermissions",
    "UacTemplatePermissions",
    "UacUserPermissions",
]
