"""Tests for the GUI profile editor limits checked before a profile is written."""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from videoipath_automation_tool.apps.profile.errors import ProfileGuiLimitError
from videoipath_automation_tool.apps.profile.gui_limits import check_gui_limits
from videoipath_automation_tool.apps.profile.model.profile_model import Profile
from videoipath_automation_tool.apps.profile.profile_api import ProfileAPI
from videoipath_automation_tool.apps.profile.profile_app import ProfileApp

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE_FILES = sorted(str(path.relative_to(FIXTURES)) for path in FIXTURES.glob("*/*.json"))


@pytest.mark.parametrize("fixture", FIXTURE_FILES)
def test_profiles_from_the_gui_have_no_violations(fixture: str) -> None:
    raw = json.loads((FIXTURES / fixture).read_text())

    assert check_gui_limits(Profile.model_validate(raw)) == []


def test_new_profile_with_defaults_has_no_violations() -> None:
    assert check_gui_limits(Profile.create("profile-a")) == []


@pytest.mark.parametrize(
    ("path", "inside", "outside"),
    [
        ("ttl", [0, 255], [-1, 256, 300]),
        ("sips.preBuffer", [0, 65535, 1.5], [-0.5, 65535.5]),
        ("sips.launchBuffer", [0, 65535], [-1, 65536]),
        ("fecc", [0, 65535], [-1, 65536]),
        ("fecr", [0, 65535], [-1, 65536]),
        ("overhead", [0, 7.7, 100], [-0.1, 100.1, 150]),
        ("srt.bufferLatency", [0, 100000], [-1]),
        ("srt.overheadBandwidth", [0, 100], [-1, 101]),
        ("redundancyControl.waitBackoffFactor", [1, 2.5, 20], [0.9, 20.1]),
        ("redundancyControl.maxWaitTimeFactor", [1, 100000], [0, 100001]),
        ("redundancyControl.waitRandomnessFactor", [0, 0.5, 10], [-0.1, 10.5, 12]),
        ("mpegVideo.gopSize", [0, 65535], [-1, 65536]),
        ("smpte2110Cfg.ptpDomain", [0, 127], [-1, 128]),
        ("smpte2110Cfg.rtpPayloadType", [96, 127], [95, 128]),
        ("smpte2110Cfg.audio.frameSize", [None, 0, 700], [-1, 701]),
        ("smpte2110Cfg.audio.linkOffset", [None, 0, 10_000_000], [-1, 10_000_001]),
        ("smpte2110Cfg.audio.nChannels", [1, 256], [0, 257]),
        # The GUI edits these in whole seconds of the stored milliseconds
        ("redundancyControl.initWaitTime", [0, 600_999], [601_000]),
        ("redundancyControl.confirmTime", [0, 60_999], [61_000]),
        ("redundancyControl.waitTime", [2_000, 600_999], [1_999, 1_000, 601_000]),
    ],
)
def test_ranges(path: str, inside: list[Any], outside: list[Any]) -> None:
    for value in inside:
        assert _violations(path, value) == [], value
    for value in outside:
        assert _violations(path, value) == [path], value


@pytest.mark.parametrize(
    ("path", "allowed", "refused"),
    [
        ("packets", 7, 9),
        ("packetLen", 204, 200),
        ("constraints.qos", "10100000", "11111111"),
        ("constraints.vlanPriority", "NC", "Off"),
        ("mpegVideo.videoCodec", "JPEG XS", "Undefined"),
        ("mpegVideo.subSampling", "4:2:0", "4:4:4"),
        ("mpegVideo.videoDepth", "10 bit", "12 bit"),
        ("smpte2110Cfg.video.resolution", "2160p", "2160p 4k"),
        ("smpte2110Cfg.video.exactFramerate", "60000/1001", "48"),
        ("smpte2110Cfg.video.colorimetry", "BT2100", "XYZ"),
        ("smpte2110Cfg.video.tcs", "SLOG3", "LINEAR"),
        ("smpte2110Cfg.video.sampling", "4:4:4", "undefined"),
        ("smpte2110Cfg.audio.sampleRate", 96000, 32000),
    ],
)
def test_options_offered_by_the_gui(path: str, allowed: Any, refused: Any) -> None:
    assert _violations(path, allowed) == []
    assert _violations(path, refused) == [path]


@pytest.mark.parametrize(
    ("codec", "rate", "ok"),
    [
        ("MPEG-1 Layer 2", 384, True),
        ("MPEG-1 Layer 2", 20, False),
        ("AAC_LC", 16, True),
        ("AAC_HE", 384, False),
        ("Dolby Digital", 640, True),
        ("Dolby Digital", 32, False),
        ("SMPTE 302M", 64, True),
        ("SMPTE 302M", 600, False),
        ("Dolby E", 600, True),
        ("Dolby E", 700, False),
    ],
)
def test_audio_rate_per_codec(codec: str, rate: int, ok: bool) -> None:
    raw = _load("2026.4.2")
    raw["audioCfg"]["p3"].update(codec=codec, rate=rate)

    paths = [v.path for v in check_gui_limits(Profile.model_validate(raw))]

    assert paths == ([] if ok else ["audioCfg.p3.rate"])


def test_name_must_not_be_empty() -> None:
    assert _violations("name", "") == ["name"]


@pytest.mark.parametrize(
    ("mode", "passphrase", "ok"),
    [("Off", "", True), ("AES128", "0123456789", True), ("AES256", "012345678", False)],
)
def test_srt_passphrase_when_encryption_is_on(mode: str, passphrase: str, ok: bool) -> None:
    raw = _load("2026.4.2")
    raw["srt"].update(encryptionMode=mode, encryptionPassphrase=passphrase)

    violations = check_gui_limits(Profile.model_validate(raw))

    assert [v.path for v in violations] == ([] if ok else ["srt.encryptionPassphrase"])
    assert all(passphrase not in str(v) for v in violations if passphrase)


def test_add_profile_refuses_values_outside_the_gui_limits() -> None:
    app, api = _app_with_fake_api()
    profile = Profile.model_validate(_with_value(_load("2026.4.2"), "ttl", 300))

    with pytest.raises(ProfileGuiLimitError) as error:
        app.add_profile(profile)

    assert [v.path for v in error.value.violations] == ["ttl"]
    assert isinstance(error.value, ValueError)
    assert api.calls == []


def test_update_profile_refuses_values_outside_the_gui_limits() -> None:
    app, api = _app_with_fake_api()
    profile = Profile.model_validate(_with_value(_load("2026.4.2"), "mpegVideo.videoDepth", "12 bit"))

    with pytest.raises(ProfileGuiLimitError):
        app.update_profile(profile)

    assert api.calls == []


def test_check_can_be_switched_off() -> None:
    app, api = _app_with_fake_api()
    profile = Profile.model_validate(_with_value(_load("2026.4.2"), "ttl", 300))

    app.add_profile(profile, check_gui_limits=False)
    app.update_profile(profile, check_gui_limits=False)

    assert api.calls == ["add", "update"]


# --- Profiles read from the server: only values changed since the read are checked ---


def test_values_stored_outside_the_gui_limits_do_not_block_other_edits(caplog: pytest.LogCaptureFixture) -> None:
    app, api = _app_with_fake_api()
    profile = _read_from_server(_with_value(_load("2026.4.2"), "ttl", 300))
    profile.description = "description-b"

    with caplog.at_level(logging.DEBUG, logger="tests.profile.gui_limits"):
        app.update_profile(profile)

    assert api.calls == ["update"]
    assert any("ttl=300" in record.getMessage() for record in caplog.records)


def test_changed_values_are_still_checked() -> None:
    app, api = _app_with_fake_api()
    profile = _read_from_server(_with_value(_load("2026.4.2"), "ttl", 300))
    profile.mpegVideo.gopSize = 70000

    with pytest.raises(ProfileGuiLimitError) as error:
        app.update_profile(profile)

    assert [v.path for v in error.value.violations] == ["mpegVideo.gopSize"]
    assert api.calls == []


def test_a_stored_value_changed_to_another_value_outside_the_limits_is_checked() -> None:
    profile = _read_from_server(_with_value(_load("2026.4.2"), "ttl", 300))
    profile.ttl = 301

    assert [v.path for v in check_gui_limits(profile)] == ["ttl"]


def test_unchanged_values_can_be_listed() -> None:
    app, _ = _app_with_fake_api()
    profile = _read_from_server(_with_value(_load("2026.4.2"), "ttl", 300))

    assert app.check_gui_limits(profile) == []
    violations = app.check_gui_limits(profile, include_unchanged=True)
    assert [(v.path, v.unchanged) for v in violations] == [("ttl", True)]


def test_audio_rate_is_checked_when_only_the_codec_changes() -> None:
    profile = _read_from_server(_load("2026.4.2"))
    profile.audioCfg.p3.codec = "SMPTE 302M"

    assert [v.path for v in check_gui_limits(profile)] == ["audioCfg.p3.rate"]


def test_srt_passphrase_is_checked_when_only_the_encryption_mode_changes() -> None:
    raw = _load("2026.4.2")
    raw["srt"].update(encryptionMode="Off", encryptionPassphrase="012345678")
    profile = _read_from_server(raw)
    profile.srt = {**profile.srt, "encryptionMode": "AES128"}

    assert [v.path for v in check_gui_limits(profile)] == ["srt.encryptionPassphrase"]


def test_clone_of_a_read_profile_is_checked_only_for_changed_values() -> None:
    app, api = _app_with_fake_api()
    source = _read_from_server(_with_value(_load("2026.4.2"), "ttl", 300))

    clone = app.clone_profile(source)
    app.add_profile(clone)
    clone.packets = 9

    with pytest.raises(ProfileGuiLimitError):
        app.add_profile(clone)
    assert api.calls == ["add"]


def test_profile_not_read_from_the_server_is_checked_in_full() -> None:
    profile = Profile.model_validate(_with_value(_load("2026.4.2"), "ttl", 300))

    assert [(v.path, v.unchanged) for v in check_gui_limits(profile)] == [("ttl", False)]


# --- Internal ---


class _FakeProfileAPI:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def add_profile(self, super_profile: Profile) -> Profile:
        self.calls.append("add")
        return super_profile

    def update_profile(self, profile: Profile) -> Profile:
        self.calls.append("update")
        return profile


def _app_with_fake_api() -> tuple[ProfileApp, _FakeProfileAPI]:
    logger = logging.getLogger("tests.profile.gui_limits")
    app = ProfileApp(vip_connector=None, logger=logger)  # type: ignore[arg-type]  # no request leaves the fake API
    api = _FakeProfileAPI()
    app._profile_api = api  # type: ignore[assignment]
    return app, api


def _read_from_server(raw: dict[str, Any]) -> Profile:
    """Build the profile the way the Profile API does when it reads one."""
    api = ProfileAPI(vip_connector=None, logger=logging.getLogger("tests.profile.gui_limits"))  # type: ignore[arg-type]
    return api._to_profile(raw)


def _load(version: str) -> dict[str, Any]:
    return json.loads((FIXTURES / version / "super_profile.json").read_text())


def _with_value(data: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    result = copy.deepcopy(data)
    target = result
    keys = path.split(".")
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = value
    return result


def _violations(path: str, value: Any) -> list[str]:
    profile = Profile.model_validate(_with_value(_load("2026.4.2"), path, value))
    return [v.path for v in check_gui_limits(profile)]
