"""Profile model vs. server data (VideoIPath 2024.4 / 2025.4 / 2026.4).

Fixtures are super profiles as the REST API returns them (anonymized).
``update`` replaces the whole profile on the server, so every stored value must
survive ``model_validate`` -> ``model_dump(by_alias=True)`` unchanged.
"""

from __future__ import annotations

import copy
import json
import warnings
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from videoipath_automation_tool.apps.profile.model.profile_model import (
    AlarmGroupTemplate,
    AlarmTemplate,
    AudioPair,
    Constraints,
    OverheadEnum,
    Profile,
    QOSEnum,
    VideoCodec,
)
from videoipath_automation_tool.connector.models.request_rest_v2 import RequestV2Patch

FIXTURES = Path(__file__).parent / "fixtures"
VERSIONS = ["2024.4.30", "2025.4.27", "2026.4.2"]
FIXTURE_FILES = sorted(str(path.relative_to(FIXTURES)) for path in FIXTURES.glob("*/*.json"))

# Keys the model sends although the API does not return them:
# ignoreCommonTailNodes is kept for older server versions and dropped by 2024.4+.
MODEL_ONLY_KEYS = {"redundancyControl.ignoreCommonTailNodes"}


@pytest.mark.parametrize("fixture", FIXTURE_FILES)
def test_round_trip_keeps_every_stored_value(fixture: str) -> None:
    raw = json.loads((FIXTURES / fixture).read_text())

    dumped = _flatten(_dump(Profile.model_validate(raw)))

    flat_raw = _flatten(raw)
    assert {key: dumped.get(key, "<missing>") for key in flat_raw} == flat_raw
    assert set(dumped) - set(flat_raw) <= MODEL_ONLY_KEYS


def test_reads_uncompressed_2110_20_profile() -> None:
    raw = json.loads((FIXTURES / "2024.4.30" / "super_profile_2110_20_uncompressed.json").read_text())

    profile = Profile.model_validate(raw)

    assert profile.smpte2110Cfg.video.resolution == "1080p"
    assert profile.smpte2110Cfg.video.exactFramerate == "50"
    assert profile.custom["com.nevion.virtuoso.smpte_2110_video_format"] == 6


def test_reads_server_keys_into_typed_fields() -> None:
    profile = Profile.model_validate(_load("2026.4.2"))

    assert profile.constraints.QOS is QOSEnum.CS5_10100000
    assert profile.audioCfg.p1.enabled is True
    assert profile.redundancyControl.includeAlarmsOnCommonTailNodes is False


def test_keeps_fields_unknown_to_the_model() -> None:
    profile = Profile.model_validate(_load("2026.4.2"))

    assert profile.model_extra is not None
    assert profile.model_extra["srt"]["srtMode"] == "srt_push"
    assert profile.model_extra["assignedTags"] == ["6a1f0c2e-0000-1000-8000-0000000000a1"]
    assert profile.model_extra["maxPathDepth"] == 0
    assert profile.smpte2110Cfg.video.model_extra == {"jpegXsCfg": {"packetMode": 1}}
    assert profile.routingOptions.model_extra == {"defaultRouting": 2}


def test_update_request_sends_unknown_fields_back() -> None:
    raw = _load("2026.4.2")
    profile = Profile.model_validate(raw)
    profile.description = "changed"

    action = RequestV2Patch().update(profile).model_dump(mode="json", by_alias=True)["actions"][0]

    assert action["_action"] == "update"
    assert action["description"] == "changed"
    assert action["srt"] == raw["srt"]
    assert action["assignedTags"] == raw["assignedTags"]
    assert action["constraints"]["qos"] == "10100000"
    assert action["audioCfg"]["p1"]["enable"] is True
    assert action["smpte2110Cfg"]["video"]["jpegXsCfg"] == {"packetMode": 1}


def test_python_field_names_still_construct_and_serialize_to_server_keys() -> None:
    constraints = Constraints(QOS=QOSEnum.CS5_10100000)
    pair = AudioPair(enabled=True)

    assert constraints.model_dump(mode="json", by_alias=True)["qos"] == "10100000"
    assert pair.model_dump(mode="json", by_alias=True)["enable"] is True


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("overhead",), 7.7),
        (("overhead",), 7),
        (("redundancyControl", "waitRandomnessFactor"), 0.5),
        (("redundancyControl", "waitRandomnessFactor"), 0),
        (("mpegVideo", "videoCodec"), "JPEG XS"),
    ],
)
def test_accepts_values_the_gui_allows(path: tuple[str, ...], value: Any) -> None:
    raw = _with_value(_load("2026.4.2"), path, value)

    dumped = _dump(Profile.model_validate(raw))

    for key in path:
        dumped = dumped[key]
    assert dumped == value


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("constraints", "vlanPriority"), "Off"),
        (("constraints", "qos"), "11111111"),
        (("mpegVideo", "videoDepth"), "12 bit"),
        (("mpegVideo", "subSampling"), "4:4:4"),
        (("mpegVideo", "videoCodec"), "Undefined"),
        (("audioCfg", "p1", "codec"), "undefined"),
        (("smpte2110Cfg", "video", "resolution"), "2160p 4k"),
        (("smpte2110Cfg", "video", "colorimetry"), "XYZ"),
        (("smpte2110Cfg", "video", "exactFramerate"), "48000/1001"),
        (("smpte2110Cfg", "video", "tcs"), "LINEAR"),
        (("smpte2110Cfg", "audio", "sampleRate"), 32000),
        (("packetLen",), 200),
        (("audioCfg", "p1", "rate"), 20),
        (("redundancyControl", "waitBackoffFactor"), 2.5),
        (("sips", "launchBuffer"), 1.5),
        # Outside the GUI limits, but stored by the API
        (("redundancyControl", "waitTime"), 1000),
        (("redundancyControl", "waitRandomnessFactor"), 12.0),
        (("ttl",), 300),
        (("packets",), 9),
        (("overhead",), 150.0),
    ],
)
def test_accepts_values_the_api_stores(path: tuple[str, ...], value: Any) -> None:
    raw = _with_value(_load("2026.4.2"), path, value)

    dumped = _dump(Profile.model_validate(raw))

    for key in path:
        dumped = dumped[key]
    assert dumped == value


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("defaultUdpPorts",), {"main": 0, "spare": 5000}),
        (("defaultTxVlans",), {"main": 100, "spare": 4097}),
        (("mbbOptions", "waitTimeMillis"), 10001),
    ],
)
def test_rejects_values_outside_server_limits(path: tuple[str, ...], value: Any) -> None:
    raw = _with_value(_load("2026.4.2"), path, value)

    with pytest.raises(ValidationError):
        Profile.model_validate(raw)


def test_overhead_enum_still_serializes_as_integer() -> None:
    profile = Profile.create("profile-a")
    profile.overhead = OverheadEnum.PERCENT_5

    assert _dump(profile)["overhead"] == 5


def test_jpeg_xs_codec_member() -> None:
    assert VideoCodec("JPEG XS") is VideoCodec.JPEG_XS


@pytest.mark.parametrize(
    "template_id",
    ["booking.normal", "booking.sips", "system.single", "system.redundant", "system.bundle", "system.databundle"],
)
def test_reads_built_in_alarm_templates_as_enum_members(template_id: str) -> None:
    data = _with_value(_load("2024.4.30"), ("alarmTemplate",), template_id)
    data["alarmGroupTemplate"] = template_id

    profile = Profile.model_validate(data)

    assert profile.alarmTemplate is AlarmTemplate(template_id)
    assert profile.alarmGroupTemplate is AlarmGroupTemplate(template_id)
    assert _dump(profile)["alarmTemplate"] == template_id


def test_keeps_other_alarm_template_ids_as_strings() -> None:
    data = _with_value(_load("2024.4.30"), ("alarmTemplate",), "template-a")

    profile = Profile.model_validate(data)

    assert profile.alarmTemplate == "template-a"
    assert _dump(profile)["alarmTemplate"] == "template-a"


def test_assigned_strings_become_enum_members() -> None:
    profile = Profile.model_validate(_load("2026.4.2"))

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        profile.mpegVideo.videoCodec = "JPEG XS"
        profile.constraints.QOS = "00101000"
        dumped = _dump(profile)

    assert profile.mpegVideo.videoCodec is VideoCodec.JPEG_XS
    assert profile.constraints.QOS is QOSEnum("00101000")
    assert dumped["mpegVideo"]["videoCodec"] == "JPEG XS"
    assert dumped["constraints"]["qos"] == "00101000"


def test_assignment_keeps_values_outside_the_enums() -> None:
    profile = Profile.model_validate(_load("2026.4.2"))

    profile.constraints.QOS = "11111111"
    profile.overhead = 7.7

    assert _dump(profile)["constraints"]["qos"] == "11111111"
    assert _dump(profile)["overhead"] == 7.7


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("mpegVideo", "videoCodec"), "JPEG-XS"),
        (("ttl",), "twenty"),
        (("mbbOptions", "waitTimeMillis"), 10001),
    ],
)
def test_invalid_assignment_fails_at_the_assignment(path: tuple[str, ...], value: Any) -> None:
    profile = Profile.model_validate(_load("2026.4.2"))
    target: Any = profile
    for name in path[:-1]:
        target = getattr(target, name)

    with pytest.raises(ValidationError):
        setattr(target, path[-1], value)


def test_assigned_dict_becomes_submodel() -> None:
    profile = Profile.model_validate(_load("2026.4.2"))

    profile.constraints = {"qos": "00101000"}

    assert isinstance(profile.constraints, Constraints)
    assert profile.constraints.QOS is QOSEnum("00101000")


def test_untyped_fields_can_still_be_assigned() -> None:
    profile = Profile.model_validate(_load("2026.4.2"))

    profile.maxPathDepth = 4
    profile.srt = {"srtMode": "srt_push", "bufferLatency": 300}

    assert _dump(profile)["maxPathDepth"] == 4
    assert _dump(profile)["srt"] == {"srtMode": "srt_push", "bufferLatency": 300}


def test_assignment_by_server_key_sets_the_typed_field() -> None:
    profile = Profile.create("profile-a")

    profile.constraints.qos = "00101000"
    profile.constraints.vlanPriority = "VI"
    profile.constraints.vlanSeparation = "Automatic"
    profile.audioCfg.p1.enable = True
    profile._id = "6a1f0c2e-24a4-4c30-9d11-000000000002"

    assert profile.constraints.QOS is QOSEnum.AF11_DSCP10_00101000
    assert profile.constraints.VLANPriority == "VI"
    assert profile.constraints.VLANSeparation == "Automatic"
    assert profile.audioCfg.p1.enabled is True
    assert profile.id == "6a1f0c2e-24a4-4c30-9d11-000000000002"
    assert profile.constraints.model_extra == {}
    assert profile.audioCfg.p1.model_extra == {}
    assert profile.model_dump(mode="json")["constraints"] == {
        "VLANSeparation": "Automatic",
        "VLANPriority": "VI",
        "QOS": "00101000",
    }


def test_assignment_to_an_unknown_name_raises() -> None:
    profile = Profile.create("profile-a")

    with pytest.raises(ValueError, match='"Profile" object has no field "ttll"'):
        profile.ttll = 5
    with pytest.raises(ValueError, match='"Constraints" object has no field "QoS"'):
        profile.constraints.QoS = "00101000"

    assert "ttll" not in _dump(profile)


def test_new_untyped_fields_can_be_passed_when_the_model_is_built() -> None:
    profile = Profile.model_validate({**_dump(Profile.create("profile-a")), "maxPathDepth": 4})

    profile.maxPathDepth = 5

    assert _dump(profile)["maxPathDepth"] == 5


# --- Internal ---


def _load(version: str) -> dict[str, Any]:
    return json.loads((FIXTURES / version / "super_profile.json").read_text())


def _flatten(data: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(data, dict) and data:
        out: dict[str, Any] = {}
        for key, value in data.items():
            out.update(_flatten(value, f"{prefix}.{key}" if prefix else key))
        return out
    return {prefix: data}


def _dump(profile: Profile) -> dict[str, Any]:
    return profile.model_dump(mode="json", by_alias=True)


def _with_value(data: dict[str, Any], path: tuple[str, ...], value: Any) -> dict[str, Any]:
    result = copy.deepcopy(data)
    target = result
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return result
