"""Profile fields the server returns but the ``Profile`` model does not type.

The model keeps such fields and sends them back unchanged on update (``extra="allow"``), so no
value is lost. They are still worth knowing about: a new field usually means a newer VideoIPath
version whose profile settings the library does not cover yet.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.profile.model.profile_model import SuperProfile

# Returned by VideoIPath 2024.4, 2025.4 or 2026.4 and kept unchanged, but not typed in the model yet.
KNOWN_UNTYPED_FIELDS = frozenset(
    {
        "srt",
        "disableSdpTransfer",
        "assignedTags",
        "doAccessControl",
        "smpte2110Cfg.video.jpegXsCfg",
        "maxPathDepth",
        "routingOptions.defaultRouting",
    }
)


def unknown_fields(profile: SuperProfile) -> list[str]:
    """Return the paths (server keys, dot-separated) of all fields the model does not type.

    Includes the fields in ``KNOWN_UNTYPED_FIELDS``. The content of an untyped field is not
    searched further.
    """
    return _extra_paths(profile, "")


# --- Internal ---


def _extra_paths(model: BaseModel, prefix: str) -> list[str]:
    paths = [f"{prefix}{key}" for key in model.model_extra or {}]
    for name, field in type(model).model_fields.items():
        value = getattr(model, name)
        key = field.alias or name
        if isinstance(value, BaseModel):
            paths += _extra_paths(value, f"{prefix}{key}.")
    return paths
