"""Compatibility of the released Inspect error API (0.15.0): names, hierarchy and messages."""

from __future__ import annotations

import pytest

from videoipath_automation_tool.apps import inspect
from videoipath_automation_tool.apps.inspect import errors
from videoipath_automation_tool.apps.inspect.model.update_topology import InspectApiUpdateTopologyResponse
from videoipath_automation_tool.utils.cross_app_errors import CommitConflict, CommitConflictError

from .conftest import load_fixture

_RELEASED_NAMES = (
    "InspectApiRestV2Header",
    "InspectCommitConflictError",
    "InspectCommitError",
    "InspectConflict",
    "InspectEntityNotFoundError",
    "InspectError",
    "InspectPendingEditsError",
    "InspectQueryTooLongError",
    "InspectSnapshotReplacedError",
    "InspectUnsupportedFieldError",
)


@pytest.mark.parametrize("name", _RELEASED_NAMES)
def test_released_names_are_exported(name: str) -> None:
    assert hasattr(inspect, name)
    assert name in inspect.__all__


def test_every_inspect_error_is_an_inspect_error() -> None:
    error_types = [
        value
        for name, value in vars(errors).items()
        if name.startswith("Inspect") and isinstance(value, type) and issubclass(value, Exception)
    ]
    assert errors.InspectCommitConflictError in error_types
    assert all(issubclass(error_type, errors.InspectError) for error_type in error_types)


@pytest.mark.parametrize(
    "error",
    [
        errors.InspectCommitConflictError([errors.InspectConflict("device-a", "device", {"label": ("a", "b")})]),
        errors.InspectEntityNotFoundError("device-a", "device"),
    ],
)
def test_except_inspect_error_still_catches(error: Exception) -> None:
    with pytest.raises(errors.InspectError):
        raise error


def test_conflict_types_share_the_cross_app_bases() -> None:
    conflict = errors.InspectConflict("device-a", "device", {"label": ("a", "b")})

    assert isinstance(conflict, CommitConflict)
    assert issubclass(errors.InspectCommitConflictError, CommitConflictError)
    assert repr(conflict) == "InspectConflict(entity_id='device-a', kind='device', fields=['label'])"


def test_conflict_message_is_unchanged() -> None:
    error = errors.InspectCommitConflictError([errors.InspectConflict("device-a", "device", {})])

    assert str(error) == (
        "Concurrent modification detected for 1 entity(ies) [device-a]; commit aborted. "
        "Rebase the transaction or commit with check_conflicts=False to override."
    )


def test_commit_error_message_is_unchanged() -> None:
    response = InspectApiUpdateTopologyResponse.model_validate(load_fixture("update_topology_fail_remove.json"))

    assert str(errors.InspectCommitError(response)).startswith("Inspect commit failed: ")


def test_query_too_long_message_keeps_the_full_load_hint() -> None:
    message = str(errors.InspectQueryTooLongError(5000, 4000))

    assert message == (
        "Collector query URL is 5000 characters, exceeding the 4000-character limit. "
        "Use a shorter projection or 'app.inspect.refresh(load=\"full\")'."
    )
