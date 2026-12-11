"""Typed exceptions for the UAC (user access control) app.

Mirrors the Inspect error hierarchy: every error derives from :class:`UacError`, conflicts are
detected client-side before anything is written, and a commit whose writes only partly succeeded
raises :class:`UacCommitError` with the full per-operation result attached.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from videoipath_automation_tool.utils.cross_app_errors import CommitConflict, CommitConflictError

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.preferences.uac.transaction import UacCommitResult, UacOperationResult


class UacError(Exception):
    """Base class for all UAC app errors."""


class UacEntityNotFoundError(UacError):
    """A UAC entity (user, role, permission template, domain, ...) referenced by a read or write does not exist."""

    def __init__(self, entity_id: str, kind: str) -> None:
        self.entity_id = entity_id
        self.kind = kind
        super().__init__(f"UAC {kind.replace('_', ' ')} '{entity_id}' was not found on the server.")


class UacRequestError(UacError):
    """A UAC action was rejected by VideoIPath."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: Any = None,
        status_code: int | None = None,
    ) -> None:
        self.code = code
        self.details = details
        self.status_code = status_code
        super().__init__(message)


class UacMalformedResponseError(UacError):
    """A successful UAC response did not contain the expected data structure."""

    def __init__(self, path: tuple[str, ...], expected: str) -> None:
        self.path = path
        self.expected = expected
        super().__init__(f"Malformed UAC response at '{'/'.join(path)}': expected {expected}.")


class UacConflict(CommitConflict):
    """One UAC entity whose server state changed between staging and commit."""


class UacCommitConflictError(CommitConflictError, UacError):
    """A concurrent modification was detected before the commit was sent; nothing was written.

    Raised by ``commit()`` after re-fetching every staged entity. Callers can inspect ``conflicts``,
    then either ``transaction.rebase()`` onto fresh state and retry, or re-commit with
    ``check_conflicts=False`` to force last-writer-wins. Also recorded as the ``error`` of a single
    operation when the server itself rejects a stale revision during the write.
    """

    conflicts: list[UacConflict]


class UacCommitError(UacError):
    """At least one staged operation failed while writing; the others may have been applied.

    UAC writes are not atomic (one request per user action, one PATCH per collection), so a commit
    can be partially applied. ``result`` holds every operation outcome: ``result.applied`` were
    written, ``result.failed`` were not (each with its ``error``). Failed operations stay staged on
    the transaction, so the caller can fix the cause, ``rebase()`` and ``commit()`` again to retry
    only those.
    """

    def __init__(self, result: UacCommitResult) -> None:
        self.result = result
        applied = len(result.applied)
        failed = result.failed
        headline = "UAC commit partially applied" if applied else "UAC commit failed"
        listed = "; ".join(_describe(operation) for operation in failed[:_MAX_LISTED_FAILURES])
        if len(failed) > _MAX_LISTED_FAILURES:
            listed += f"; and {len(failed) - _MAX_LISTED_FAILURES} more"
        super().__init__(
            f"{headline}: {applied} of {len(result.operations)} operation(s) applied, {len(failed)} failed "
            f"({listed}). Failed operations stay staged; see error.result, then rebase() and commit() to retry."
        )

    @property
    def partial(self) -> bool:
        """``True`` if some operations were applied even though others failed."""
        return bool(self.result.applied)

    @property
    def applied(self) -> list[UacOperationResult]:
        return self.result.applied

    @property
    def failed(self) -> list[UacOperationResult]:
        return self.result.failed


class UacPendingEditsError(UacError):
    """``refresh()`` was called while the affected sections still have staged setter edits."""

    def __init__(self, keys: list[tuple[str, str]]) -> None:
        self.keys = list(keys)
        listed = ", ".join(f"{kind} {entity_id}" for kind, entity_id in self.keys)
        super().__init__(
            f"Cannot refresh while edits are pending ({listed}). Commit them with update(), "
            f"or call refresh(discard_pending=True)."
        )


class UacInvalidPermissionsError(UacError, ValueError):
    """Permissions or references this VideoIPath server does not support; nothing was staged.

    Raised before anything is written. Resource types, their verbs and the default roles differ
    between VideoIPath versions, and the server silently drops resource types it does not know and
    stores references to roles or templates that do not exist. ``uac.resource_types`` lists what
    this server supports.
    """

    def __init__(self, kind: str, entity_id: str, problems: list[str], *, server_version: str | None = None) -> None:
        self.kind = kind
        self.entity_id = entity_id
        self.problems = list(problems)
        self.server_version = server_version
        server = f"VideoIPath {server_version}" if server_version else "this VideoIPath server"
        listed = "; ".join(self.problems)
        super().__init__(f"UAC {kind.replace('_', ' ')} '{entity_id}' is not valid on {server}: {listed}.")


# --- Internal ---

_MAX_LISTED_FAILURES = 5


def _describe(operation: UacOperationResult) -> str:
    kind = operation.kind.replace("_", " ")
    return f"{operation.action} {kind} '{operation.entity_id}': {operation.message}"


__all__ = [
    "UacCommitConflictError",
    "UacCommitError",
    "UacConflict",
    "UacEntityNotFoundError",
    "UacError",
    "UacInvalidPermissionsError",
    "UacMalformedResponseError",
    "UacPendingEditsError",
    "UacRequestError",
]
