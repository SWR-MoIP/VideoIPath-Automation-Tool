from __future__ import annotations

from videoipath_automation_tool.utils import cross_app_utils
from videoipath_automation_tool.utils.cross_app_errors import CommitConflict, CommitConflictError
from videoipath_automation_tool.utils.cross_app_utils import (
    encode_req_path,
    field_diffs,
    format_repr,
    parse_videoipath_version,
)


def test_encode_preserves_grammar_characters_and_encodes_spaces() -> None:
    encoded = encode_req_path("/a b/*/x,y/'z'/\"q\"/id:1")

    assert encoded == "/a%20b/*/x,y/'z'/%22q%22/id%3A1"


def test_encode_does_not_enforce_the_length_limit() -> None:
    path = "/" + "a" * (cross_app_utils.MAX_QUERY_LENGTH + 10)

    assert encode_req_path(path) == path


def test_format_repr_skips_unavailable_values() -> None:
    class _Probe:
        pass

    text = format_repr(
        _Probe(),
        id="a",
        label=lambda: (_ for _ in ()).throw(RuntimeError("unavailable")),
        extra=None,
    )

    assert text == "_Probe(id='a')"


def test_field_diffs_returns_changed_values() -> None:
    assert field_diffs({"a": 1, "b": "same"}, {"a": 2, "b": "same", "c": True}) == {
        "a": (1, 2),
        "c": (None, True),
    }


def test_commit_conflict_error_lists_conflicting_ids() -> None:
    error = CommitConflictError([CommitConflict("a", "user", {}), CommitConflict("b", "role", {})])

    assert "for 2 entity(ies) [a, b]; commit aborted" in str(error)
    assert [conflict.entity_id for conflict in error.conflicts] == ["a", "b"]


def test_videoipath_version_is_parsed_to_major_and_minor() -> None:
    assert parse_videoipath_version("2025.4.9") == (2025, 4)
    assert parse_videoipath_version("2024.1") == (2024, 1)
    assert parse_videoipath_version("2025") is None
    assert parse_videoipath_version("dev.build") is None
