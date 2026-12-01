"""Typed exceptions for the Inspect app.

The Inspect surface has semantics that a raw HTTP envelope cannot express:
commit success is a three-flag check, concurrent writes are
detected client-side, and over-long projection URLs are
rejected by the proxy before they reach the server. These exceptions carry the
structured detail callers need to react without parsing raw responses.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from videoipath_automation_tool.utils.cross_app_errors import ApiCommitError, GeneralApiError

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.inspect.model.update_topology import InspectApiUpdateTopologyResponse


class InspectError(GeneralApiError):
    """Base class for all Inspect app errors."""


class InspectCommitError(ApiCommitError, InspectError):
    """A commit failed (validation gate or apply gate).

    HTTP/envelope success is not commit success: the server can return ``header.ok == true``
    while ``data.res.ok`` or ``data.validation.result.ok`` is ``false``. This carries the full
    typed response so callers can inspect ``validation.details`` and ``res.msg``.
    """

    def __init__(self, response: InspectApiUpdateTopologyResponse) -> None:
        self.response = response
        self.result = response.data.res
        self.validation = response.data.validation
        messages = list(self.result.msg) + list(self.validation.result.msg)
        detail = "; ".join(m for m in messages if m) or "commit rejected by the server"
        super().__init__(f"API commit failed: {detail}")


class InspectUnsupportedFieldError(InspectError, ValueError):
    """A ``typeFields`` write names a key the vertex edit form does not have.

    ``replaceVertices`` silently drops unknown ``typeFields`` keys and still reports success.
    The assignment is rejected before it is staged. ``entity_id``, ``field`` (the wire path) and
    ``kind`` identify the rejected write.
    """

    def __init__(self, entity_id: str, field: str, kind: str = "vertex") -> None:
        self.entity_id = entity_id
        self.field = field
        self.kind = kind
        super().__init__(f"Inspect {kind} '{entity_id}' has no '{field}' on its edit form; the field was not staged.")


class InspectSnapshotReplacedError(InspectError):
    """A write targeted a snapshot that ``refresh()`` has already replaced.

    Reads on a held object stay a point-in-time view of that snapshot. Re-fetch the object
    from the app before changing it.
    """

    def __init__(self, entity_id: str | None = None) -> None:
        self.entity_id = entity_id
        target = f" '{entity_id}'" if entity_id else ""
        super().__init__(
            f"Inspect object{target} belongs to a snapshot replaced by refresh(); re-fetch the object after refresh()."
        )


class InspectPendingEditsError(InspectError):
    """``refresh()`` was called while the current snapshot still has staged edits."""

    def __init__(self, keys: list[tuple[str, str]]) -> None:
        self.keys = list(keys)
        listed = ", ".join(f"{kind} {entity_id}" for kind, entity_id in self.keys)
        super().__init__(
            f"Cannot refresh while edits are pending ({listed}). Commit them, or call refresh(discard_pending=True)."
        )


__all__ = [
    "InspectCommitError",
    "InspectError",
    "InspectPendingEditsError",
    "InspectSnapshotReplacedError",
    "InspectUnsupportedFieldError",
]
