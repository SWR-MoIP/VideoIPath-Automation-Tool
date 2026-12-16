"""Limits of the VideoIPath GUI profile editor (VideoIPath 2024.4, 2025.4 and 2026.4).

The ``Profile`` model accepts every value the server stores, so reading never fails. The server
also stores values the GUI does not allow (e.g. ``ttl`` 300 or ``videoDepth`` "12 bit" via the API).
These limits are checked before a profile is written, so the library only writes what the GUI
profile editor would write. A profile read from the server is only checked for values changed
since it was read: the values it was read with are already stored, and writing them back changes
nothing.

The limits are the same in all three versions, except that the video codec ``JPEG XS`` exists
from VideoIPath 2025.4 on (2024.4 refuses it with ``400``). Newer enum values such as the
frame rate ``48`` or the colorimetry ``XYZ`` are stored by the server but not offered by the GUI.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from videoipath_automation_tool.apps.profile.model.profile_model import (
    SMPTE_302M_FIXED_RATE,
    QOSEnum,
    RateEnumAAC,
    RateEnumDolbyDigital,
    RateEnumMPEG1Layer2,
)

if TYPE_CHECKING:
    from videoipath_automation_tool.apps.profile.model.profile_model import SuperProfile


class ProfileGuiLimitViolation(BaseModel):
    """A profile value outside the limits of the GUI profile editor."""

    path: str
    value: Any
    rule: str
    unchanged: bool = False
    """The value is unchanged since the profile was read from the server."""

    def __str__(self) -> str:
        return f"{self.path}={self.value!r}: {self.rule}"


def check_gui_limits(profile: SuperProfile, *, include_unchanged: bool = False) -> list[ProfileGuiLimitViolation]:
    """Return the values of ``profile`` that the GUI profile editor would not accept.

    Values are checked as they are sent to the server (API keys, e.g. ``constraints.qos``).
    Fields the GUI does not show (unknown to the model, e.g. from newer versions) are not checked.
    For a profile read from the server (or a clone of one), values unchanged since the read are
    left out unless ``include_unchanged`` is True; they are then marked ``unchanged``.
    """
    data = profile.model_dump(mode="json", by_alias=True)
    read = profile._read_values
    violations: list[ProfileGuiLimitViolation] = []

    def add(path: str, value: Any, rule: str, inputs: tuple[str, ...] = ()) -> None:
        # ``inputs``: the API paths the rule depends on (default: ``path``).
        unchanged = read is not None and all(_get(read, key) == _get(data, key) for key in inputs or (path,))
        if include_unchanged or not unchanged:
            violations.append(ProfileGuiLimitViolation(path=path, value=value, rule=rule, unchanged=unchanged))

    if not data.get("name"):
        add("name", data.get("name"), "must not be empty")

    for path, low, high in RANGES:
        value = _get(data, path)
        if value is _MISSING:
            continue
        value = 0 if value is None and path in NULL_AS_ZERO else value
        if value is None or not _in_range(value, low, high):
            add(path, value, _range_text(low, high))

    for path, low, high in RANGES_SECONDS:
        value = _get(data, path)
        if value is _MISSING:
            continue
        if not isinstance(value, (int, float)) or not low <= int(value // 1000) <= high:
            add(path, value, f"{_range_text(low, high)} seconds (value in milliseconds)")

    srt = data.get("srt")
    if isinstance(srt, dict):
        passphrase = srt.get("encryptionPassphrase") or ""
        if srt.get("encryptionMode", "Off") != "Off" and len(passphrase) < 10:
            add(
                "srt.encryptionPassphrase",
                "<hidden>",
                "at least 10 characters when encryption is on",
                inputs=("srt.encryptionMode", "srt.encryptionPassphrase"),
            )

    for path, allowed in OPTIONS.items():
        value = _get(data, path)
        if value is not _MISSING and value not in allowed:
            add(path, value, f"one of {sorted(allowed, key=str)}")

    for pair, cfg in (data.get("audioCfg") or {}).items():
        if not isinstance(cfg, dict):
            continue
        rate, codec = cfg.get("rate"), cfg.get("codec")
        rate_path, codec_path = f"audioCfg.{pair}.rate", f"audioCfg.{pair}.codec"
        if not _in_range(rate, 16, 640):
            add(rate_path, rate, _range_text(16, 640))
        elif codec in AUDIO_RATES and rate not in AUDIO_RATES[codec]:
            rule = f"one of {sorted(AUDIO_RATES[codec])} for codec {codec!r}"
            add(rate_path, rate, rule, inputs=(rate_path, codec_path))
        if codec not in AUDIO_CODECS:
            add(codec_path, codec, f"one of {sorted(AUDIO_CODECS)}")

    return violations


# --- Limits ---

# (path, min, max); None = no limit
RANGES: list[tuple[str, float | None, float | None]] = [
    ("ttl", 0, 255),
    ("sips.preBuffer", 0, 65535),
    ("sips.launchBuffer", 0, 65535),
    ("fecc", 0, 65535),
    ("fecr", 0, 65535),
    ("overhead", 0, 100),
    ("srt.bufferLatency", 0, None),
    ("srt.overheadBandwidth", 0, 100),
    ("redundancyControl.waitBackoffFactor", 1, 20),
    ("redundancyControl.maxWaitTimeFactor", 1, 100000),
    ("redundancyControl.waitRandomnessFactor", 0, 10),
    ("mbbOptions.waitTimeMillis", 0, 10000),
    ("mpegVideo.gopSize", 0, 65535),
    ("smpte2110Cfg.ptpDomain", 0, 127),
    ("smpte2110Cfg.rtpPayloadType", 96, 127),
    ("smpte2110Cfg.audio.frameSize", 0, 700),
    ("smpte2110Cfg.audio.linkOffset", 0, 10_000_000),
    ("smpte2110Cfg.audio.nChannels", 1, 256),
]
NULL_AS_ZERO = {"smpte2110Cfg.audio.frameSize", "smpte2110Cfg.audio.linkOffset"}

# The GUI edits these in whole seconds; the API stores milliseconds.
RANGES_SECONDS: list[tuple[str, int, int]] = [
    ("redundancyControl.initWaitTime", 0, 600),
    ("redundancyControl.confirmTime", 0, 60),
    ("redundancyControl.waitTime", 2, 600),
]

# Values offered by the GUI drop-downs.
OPTIONS: dict[str, set[Any]] = {
    "packets": {1, 2, 3, 4, 5, 6, 7},
    "packetLen": {188, 204},
    "constraints.vlanSeparation": {"None", "Static Only", "Automatic"},
    "constraints.vlanPriority": {"Use Card Setting", "BK", "BE", "EE", "CA", "VI", "VO", "IC", "NC"},
    "constraints.qos": {member.value for member in QOSEnum},
    "protection": {"None", "SIPS", "SIPS (highest resilience)", "EPP (active)", "EPP (passive)", "PPR", "DPR"},
    "fecs": {"None", "Single", "Double"},
    "mpegVideo.videoCodec": {"MPEG-2", "H.264", "H.265", "AVC-I 50", "AVC-I 100", "J2K", "TICO", "JPEG XS"},
    "mpegVideo.subSampling": {"4:2:0", "4:2:2"},
    "mpegVideo.videoDepth": {"8 bit", "10 bit"},
    "mpegVideo.entropyEncoding": {"CAVLC", "CABAC"},
    "mpegVideo.gopStruct": {"Automatic", "IP", "IPB", "IPBB", "IPBBB", "IPBBBB"},
    "smpte2110Cfg.video.bitDepth": {"8 bit", "10 bit", "12 bit", "16 bit", "16f bit"},
    "smpte2110Cfg.video.colorimetry": {"BT601", "BT709", "BT2020", "BT2100"},
    "smpte2110Cfg.video.exactFramerate": {"24", "25", "30000/1001", "30", "50", "60000/1001", "60"},
    "smpte2110Cfg.video.packedMode": {"2110GPM", "2110BPM"},
    "smpte2110Cfg.video.resolution": {"480i", "576i", "720p", "1080i", "1080p", "2160p"},
    "smpte2110Cfg.video.sampling": {"4:4:4", "4:2:2", "4:2:0"},
    "smpte2110Cfg.video.tcs": {"SDR", "PQ", "HLG", "SLOG3"},
    "smpte2110Cfg.video.tp": {"2110TPN", "2110TPNL", "2110TPW"},
    "smpte2110Cfg.audio.bitDepth": {"L16", "L20", "L24", "L32", "AM824"},
    "smpte2110Cfg.audio.sampleRate": {44100, 48000, 96000},
}

AUDIO_CODECS = {"MPEG-1 Layer 2", "AAC_LC", "AAC_HE", "SMPTE 302M", "Dolby E", "Dolby Digital"}
_RATES_MPEG = {member.value for member in RateEnumMPEG1Layer2}
_RATES_AAC = {member.value for member in RateEnumAAC}
_RATES_DOLBY_DIGITAL = {member.value for member in RateEnumDolbyDigital}
# Dolby E: free input, only the 16..640 range applies. SMPTE 302M: no input, the GUI sets a fixed rate.
AUDIO_RATES: dict[str, set[int]] = {
    "MPEG-1 Layer 2": _RATES_MPEG,
    "AAC_LC": _RATES_AAC,
    "AAC_HE": _RATES_AAC,
    "Dolby Digital": _RATES_DOLBY_DIGITAL,
    "SMPTE 302M": {SMPTE_302M_FIXED_RATE},
}


# --- Internal ---

_MISSING = object()


def _get(data: dict[str, Any], path: str) -> Any:
    value: Any = data
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return _MISSING
        value = value[key]
    return value


def _in_range(value: Any, low: float | None, high: float | None) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return (low is None or value >= low) and (high is None or value <= high)


def _range_text(low: float | None, high: float | None) -> str:
    if high is None:
        return f">= {low}"
    return f"{low}..{high}"
