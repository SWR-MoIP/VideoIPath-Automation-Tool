"""Pydantic base models shared by several apps (Inspect, Preferences/UAC)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ApiBaseModel(BaseModel):
    """Base for wire models: accepts field names and aliases, keeps unknown server fields."""

    model_config = ConfigDict(populate_by_name=True, validate_assignment=True, extra="allow")


class InternalModel(BaseModel):
    """Base for validated, mutable in-memory objects."""

    model_config = ConfigDict(validate_assignment=True, arbitrary_types_allowed=True)


class FrozenModel(InternalModel):
    """Immutable, slot-backed variant of :class:`InternalModel`."""

    model_config = ConfigDict(frozen=True, slots=True, validate_assignment=True, arbitrary_types_allowed=True)


__all__ = ["ApiBaseModel", "FrozenModel", "InternalModel"]
