"""Error building blocks shared by apps that stage writes and check for conflicts (Inspect, UAC).

Each app still raises its own subclass (e.g. ``InspectCommitConflictError``), so ``except <App>Error``
keeps catching it; the shared bases only avoid duplicating the conflict record and message.
"""

from __future__ import annotations


class CommitConflict:
    """One entity whose server state changed between staging and commit."""

    def __init__(self, entity_id: str, kind: str, field_diffs: dict[str, tuple[object, object]]) -> None:
        self.entity_id = entity_id
        self.kind = kind
        # field -> (staged_baseline_value, current_server_value)
        self.field_diffs = field_diffs

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(entity_id={self.entity_id!r}, kind={self.kind!r}, fields={list(self.field_diffs)})"
        )


class CommitConflictError(Exception):
    """A concurrent modification was detected before the commit was sent; nothing was written.

    The commit is aborted as a whole. Callers can inspect ``conflicts``, then either
    ``transaction.rebase()`` onto fresh state and retry, or re-commit with ``check_conflicts=False``
    to force last-writer-wins.
    """

    def __init__(self, conflicts: list[CommitConflict]) -> None:
        self.conflicts = conflicts
        ids = ", ".join(c.entity_id for c in conflicts)
        super().__init__(
            f"Concurrent modification detected for {len(conflicts)} entity(ies) [{ids}]; commit aborted. "
            f"Rebase the transaction or commit with check_conflicts=False to override."
        )


__all__ = ["CommitConflict", "CommitConflictError"]
