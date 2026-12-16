"""Wire models of the server's permission catalog (``/rest/v2/data/status/system/enums/security``).

The catalog lists the resource types a role can grant permissions on, with their verbs and domain
mode. It differs between VideoIPath versions (e.g. 2025 dropped most ``app…`` types and added
``CCM``; 2026 added ``filter`` and reduced ``deviceMatrix`` to ``update``), so UAC reads it from the
server instead of hard-coding it.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from videoipath_automation_tool.apps.preferences.uac.model.common import UacApiBaseModel, UacDescription

# Role types VideoIPath knows ("Unknown type" otherwise). A domain role holds resource types of
# domain mode "normal" / "domainAutomatic", a global role those of domain mode "global".
UacRoleType = Literal["domainRole", "globalRole"]


class UacApiSecurityVerb(UacApiBaseModel):
    descriptor: UacDescription = Field(default_factory=UacDescription)
    sort_order: int = Field(default=0, alias="sortOrder")


class UacApiResourceTypeSecurity(UacApiBaseModel):
    domain_mode: str = Field(alias="domainMode")
    verbs: dict[str, UacApiSecurityVerb] = Field(default_factory=dict)


class UacApiResourceTypeProps(UacApiBaseModel):
    category: str = ""
    security: UacApiResourceTypeSecurity


class UacApiResourceType(UacApiBaseModel):
    """One ``resourceType`` enum entry; ``label`` is the id used in role permissions, e.g. ``device``."""

    id: str = Field(alias="label")
    description: UacDescription = Field(default_factory=UacDescription, alias="desc")
    value: int | None = None
    props: UacApiResourceTypeProps


class UacApiEnumValue(UacApiBaseModel):
    """A plain enum entry, e.g. a ``resourceCategory`` (``devices`` -> "Device")."""

    id: str = Field(alias="label")
    description: UacDescription = Field(default_factory=UacDescription, alias="desc")
    value: int | None = None


class UacApiSecurityCatalog(UacApiBaseModel):
    resource_types: dict[str, UacApiResourceType] = Field(default_factory=dict, alias="resourceType")
    resource_categories: dict[str, UacApiEnumValue] = Field(default_factory=dict, alias="resourceCategory")
    domain_modes: dict[str, UacApiEnumValue] = Field(default_factory=dict, alias="domainMode")


__all__ = [
    "UacApiEnumValue",
    "UacApiResourceType",
    "UacApiResourceTypeProps",
    "UacApiResourceTypeSecurity",
    "UacApiSecurityCatalog",
    "UacApiSecurityVerb",
    "UacRoleType",
]
