from __future__ import annotations

from typing import Any

from pydantic import Field

from videoipath_automation_tool.apps.inspect.model.actions import (
    InspectApiEdgeForm,
    InspectApiLookupInspectDeviceFields,
    InspectApiVertexEditForm,
)
from videoipath_automation_tool.apps.inspect.model.common import (
    InspectApiBaseModel,
    InspectApiPostRequestHeader,
)
from videoipath_automation_tool.apps.inspect.model.ngraph import (
    InspectApiNGraphResourceTransform,
)
from videoipath_automation_tool.utils.cross_app_models import ApiResponseBaseModel, ApiResponseDataBaseModel

# The verified per-kind write shapes (2025.4.9):
# - replaceDevices takes the device *edit form* (lookupInspectDevice.fields); the raw baseDevice
#   element is rejected (coordinates + localAssignedTags are mandatory).
# - replaceVertices takes the vertex *edit form* (lookupInspectVertexById.fields); update-only.
# - replaceEdges takes the raw persisted edge form (lookupInspectEdgesByIds).
# dict fallbacks keep the models permissive for hand-built payloads.
InspectApiReplaceDevice = InspectApiLookupInspectDeviceFields | dict[str, Any]
InspectApiReplaceVertex = InspectApiVertexEditForm | dict[str, Any]
InspectApiReplaceEdge = InspectApiEdgeForm | dict[str, Any]
InspectApiReplaceResourceTransform = InspectApiNGraphResourceTransform | dict[str, Any]


class InspectApiUpdateTopologyData(InspectApiBaseModel):
    replaceDevices: dict[str, InspectApiReplaceDevice] = Field(default_factory=dict)
    replaceVertices: dict[str, InspectApiReplaceVertex] = Field(default_factory=dict)
    replaceEdges: dict[str, InspectApiReplaceEdge] = Field(default_factory=dict)
    replaceResourceTransforms: dict[str, InspectApiReplaceResourceTransform] = Field(default_factory=dict)
    addExternalEdges: list[InspectApiEdgeForm | dict[str, Any]] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)
    force: bool = False


class InspectApiUpdateTopologyRequest(InspectApiBaseModel):
    header: InspectApiPostRequestHeader = Field(default_factory=InspectApiPostRequestHeader)
    data: InspectApiUpdateTopologyData = Field(default_factory=InspectApiUpdateTopologyData)


class InspectApiUpdateTopologyResult(InspectApiBaseModel):
    msg: list[str] = Field(default_factory=list)
    ok: bool


class InspectApiUpdateTopologyValidationDetail(InspectApiBaseModel):
    isCancel: bool | None = None
    isProduct: bool | None = None
    resolvable: bool | None = None
    rev: str | None = None
    status: int | str | None = None
    type: str | None = None


class InspectApiUpdateTopologyValidation(InspectApiBaseModel):
    createIds: list[str] = Field(default_factory=list)
    details: dict[str, InspectApiUpdateTopologyValidationDetail] = Field(default_factory=dict)
    result: InspectApiUpdateTopologyResult


class InspectApiUpdateTopologyResponseData(InspectApiBaseModel, ApiResponseDataBaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)
    res: InspectApiUpdateTopologyResult
    validation: InspectApiUpdateTopologyValidation

    @property
    def success(self) -> bool:
        return self.res.ok and self.validation.result.ok


class InspectApiUpdateTopologyResponse(InspectApiBaseModel, ApiResponseBaseModel[InspectApiUpdateTopologyResponseData]):
    @property
    def committed(self) -> bool:
        """Alias to .success()"""
        return self.success


__all__ = [
    "InspectApiReplaceDevice",
    "InspectApiReplaceEdge",
    "InspectApiReplaceResourceTransform",
    "InspectApiReplaceVertex",
    "InspectApiUpdateTopologyData",
    "InspectApiUpdateTopologyRequest",
    "InspectApiUpdateTopologyResponse",
    "InspectApiUpdateTopologyResponseData",
    "InspectApiUpdateTopologyResult",
    "InspectApiUpdateTopologyValidation",
    "InspectApiUpdateTopologyValidationDetail",
]
