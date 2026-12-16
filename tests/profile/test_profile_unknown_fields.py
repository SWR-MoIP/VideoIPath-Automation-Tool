"""Fields the server returns but the Profile model does not type: found, kept, reported once."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from videoipath_automation_tool.apps.profile.model.profile_model import Profile
from videoipath_automation_tool.apps.profile.profile_api import ProfileAPI
from videoipath_automation_tool.apps.profile.unknown_fields import KNOWN_UNTYPED_FIELDS, unknown_fields
from videoipath_automation_tool.connector.models.response_rest_v2 import ResponseV2Get

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE_FILES = sorted(str(path.relative_to(FIXTURES)) for path in FIXTURES.glob("*/*.json"))


@pytest.mark.parametrize("fixture", FIXTURE_FILES)
def test_supported_versions_return_only_known_untyped_fields(fixture: str) -> None:
    profile = Profile.model_validate(json.loads((FIXTURES / fixture).read_text()))

    assert set(unknown_fields(profile)) <= KNOWN_UNTYPED_FIELDS


def test_paths_use_server_keys_and_stop_at_untyped_fields() -> None:
    data = _with_new_fields(_load("2026.4.2"))

    paths = unknown_fields(Profile.model_validate(data))

    assert {"newTopLevel", "constraints.newConstraint", "audioCfg.p1.newAudio"} <= set(paths)
    assert "srt" in paths
    assert not [path for path in paths if path.startswith("srt.")]


def test_new_fields_are_sent_back_unchanged() -> None:
    data = _with_new_fields(_load("2026.4.2"))

    dumped = Profile.model_validate(data).model_dump(mode="json", by_alias=True)

    assert dumped["newTopLevel"] == data["newTopLevel"]
    assert dumped["constraints"]["newConstraint"] == data["constraints"]["newConstraint"]
    assert dumped["audioCfg"]["p1"]["newAudio"] == data["audioCfg"]["p1"]["newAudio"]


def test_reading_warns_once_per_new_field(caplog: pytest.LogCaptureFixture) -> None:
    data = _with_new_fields(_load("2026.4.2"))
    api = _api_returning([data, data])

    with caplog.at_level(logging.DEBUG, logger=_LOGGER_NAME):
        api.get_profiles()
        api.get_profiles()

    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert sorted(warnings) == sorted(
        f"Profile field '{path}' is not in the model (VideoIPath 2026.4.2); it is kept and sent back unchanged. "
        "A newer videoipath-automation-tool may type it; if not, please open an issue."
        for path in ("newTopLevel", "constraints.newConstraint", "audioCfg.p1.newAudio")
    )


def test_failing_version_lookup_does_not_fail_the_read(caplog: pytest.LogCaptureFixture) -> None:
    connector = _FakeConnectorWithoutVersion(_FakeRest([_with_new_fields(_load("2026.4.2"))]))
    api = ProfileAPI(vip_connector=connector, logger=logging.getLogger(_LOGGER_NAME))  # type: ignore[arg-type]

    with caplog.at_level(logging.WARNING, logger=_LOGGER_NAME):
        profiles = api.get_profiles()

    assert profiles is not None and len(profiles) == 1
    assert all("(VideoIPath unknown version)" in record.getMessage() for record in caplog.records)


def test_known_untyped_fields_do_not_warn(caplog: pytest.LogCaptureFixture) -> None:
    api = _api_returning([_load("2026.4.2")])

    with caplog.at_level(logging.DEBUG, logger=_LOGGER_NAME):
        api.get_profiles()

    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]
    assert any("'srt' is not typed" in record.getMessage() for record in caplog.records)


# --- Internal ---

_LOGGER_NAME = "tests.profile.unknown_fields"


class _FakeRest:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self._items = items

    def get(self, url_path: str) -> ResponseV2Get:
        header = {
            "auth": True,
            "caption": "Operation Successful",
            "code": "OK",
            "errorDetails": [],
            "id": "",
            "msg": [],
            "ok": True,
            "user": "test-user",
        }
        data = {"config": {"pathman": {"profiles": {"_items": self._items}}}}
        return ResponseV2Get.model_validate({"header": header, "data": data})


class _FakeConnector:
    videoipath_version = "2026.4.2"

    def __init__(self, rest: _FakeRest) -> None:
        self.rest = rest


class _FakeConnectorWithoutVersion:
    def __init__(self, rest: _FakeRest) -> None:
        self.rest = rest

    @property
    def videoipath_version(self) -> str:
        raise Exception("Error while fetching VideoIPath version: connection refused")


def _api_returning(items: list[dict[str, Any]]) -> ProfileAPI:
    connector = _FakeConnector(_FakeRest(items))
    return ProfileAPI(vip_connector=connector, logger=logging.getLogger(_LOGGER_NAME))  # type: ignore[arg-type]


def _load(version: str) -> dict[str, Any]:
    return json.loads((FIXTURES / version / "super_profile.json").read_text())


def _with_new_fields(data: dict[str, Any]) -> dict[str, Any]:
    data = json.loads(json.dumps(data))
    data["newTopLevel"] = {"a": 1}
    data["constraints"]["newConstraint"] = "value-a"
    data["audioCfg"]["p1"]["newAudio"] = 7
    data["srt"] = {**(data.get("srt") or {}), "newSrtKey": True}
    return data
