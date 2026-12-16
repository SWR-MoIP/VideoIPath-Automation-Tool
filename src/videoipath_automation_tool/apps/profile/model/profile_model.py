from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from videoipath_automation_tool.utils.cross_app_utils import generate_uuid_4

# REST V2 Model


# --- Enumerates ---
class AlarmTemplate(str, Enum):
    """Alarm templates built into VideoIPath. The server may offer further templates; their ids are kept as strings."""

    NONE = "None"
    NORMAL_BOOKING_WITH_LOS = "booking.normal"
    SIPS_BOOKING_WITH_LOS_LOR = "booking.sips"
    SINGLE_SERVICE = "system.single"
    REDUNDANT_SERVICES = "system.redundant"
    BUNDLED_SERVICES = "system.bundle"
    BUNDLED_DATA_SERVICES = "system.databundle"


class AlarmGroupTemplate(str, Enum):
    """Alarm templates built into VideoIPath. The server may offer further templates; their ids are kept as strings."""

    NONE = "None"
    NORMAL_BOOKING_WITH_LOS = "booking.normal"
    SIPS_BOOKING_WITH_LOS_LOR = "booking.sips"
    SINGLE_SERVICE = "system.single"
    REDUNDANT_SERVICES = "system.redundant"
    BUNDLED_SERVICES = "system.bundle"
    BUNDLED_DATA_SERVICES = "system.databundle"


class QOSEnum(str, Enum):
    CS0_00000000 = "00000000"
    CS1_00100000 = "00100000"
    CS2_01000000 = "01000000"
    CS3_01100000 = "01100000"
    CS4_10000000 = "10000000"
    CS5_10100000 = "10100000"
    CS6_11000000 = "11000000"
    CS7_11100000 = "11100000"
    AF11_DSCP10_00101000 = "00101000"
    AF12_DSCP12_00110000 = "00110000"
    AF13_DSCP14_00111000 = "00111000"
    AF21_DSCP18_01001000 = "01001000"
    AF22_DSCP20_01010000 = "01010000"
    AF23_DSCP22_01011000 = "01011000"
    AF31_DSCP26_01101000 = "01101000"
    AF32_DSCP28_01110000 = "01110000"
    AF33_DSCP30_01111000 = "01111000"
    AF41_DSCP34_10001000 = "10001000"
    AF42_DSCP36_10010000 = "10010000"
    AF43_DSCP38_10011000 = "10011000"
    VA_DSCP44_10110000 = "10110000"
    EF_DSCP46_10111000 = "10111000"


class VLANPriorityEnum(str, Enum):
    USE_CARD_SETTINGS = "Use Card Setting"
    BK_BACKGROUND = "BK"
    BE_BEST_EFFORT = "BE"
    EE_EXCELLENT_EFFORT = "EE"
    CA_CRITICAL_APPLICATIONS = "CA"
    VI_VIDEO = "VI"
    VO_VOICE = "VO"
    IC_INTERNETWORK_CONTROL = "IC"
    NC_NETWORK_CONTROL = "NC"
    OFF = "Off"


class VLANSeparationEnum(str, Enum):
    NONE = "None"
    STATIC_ONLY = "Static Only"
    AUTOMATIC = "Automatic"


class PacketLen(int, Enum):
    _188 = 188
    _204 = 204


class Protection(str, Enum):
    NONE = "None"
    SIPS = "SIPS"
    SIPS_HIGHEST_RESILIENCE = "SIPS (highest resilience)"
    EPP_ACTIVE = "EPP (active)"
    EPP_PASSIVE = "EPP (passive)"
    PPR = "PPR"
    DPR = "DPR"


class SeverityTriggerLevel(int, Enum):
    DISABLED = 0
    CLEARED = 1
    NOTIFICATION = 2
    WARNING = 3
    MINOR = 4
    MAJOR = 5
    CRITICAL = 6


class SaTriggerLevel(int, Enum):
    NONE = 0
    PARTIAL = 1
    FULL = 2


class FecsEnum(str, Enum):
    NONE = "None"
    SINGLE = "Single"
    DOUBLE = "Double"


class OverheadEnum(int, Enum):
    """Common FEC overhead values. ``SuperProfile.overhead`` accepts any number."""

    NONE = 0
    PERCENT_1 = 1
    PERCENT_2 = 2
    PERCENT_3 = 3
    PERCENT_4 = 4
    PERCENT_5 = 5
    PERCENT_6 = 6
    PERCENT_8 = 8
    PERCENT_10 = 10
    PERCENT_12 = 12
    PERCENT_15 = 15
    PERCENT_25 = 25


class GopStruct(str, Enum):
    AUTOMATIC = "Automatic"
    IP = "IP"
    IPB = "IPB"
    IPBB = "IPBB"
    IPBBB = "IPBBB"
    IPBBBB = "IPBBBB"


class SubSampling(str, Enum):
    _4_2_0 = "4:2:0"
    _4_2_2 = "4:2:2"
    _4_4_4 = "4:4:4"
    UNDEFINED = "undefined"


class VideoDepth(str, Enum):
    _8_BIT = "8 bit"
    _10_BIT = "10 bit"
    _12_BIT = "12 bit"
    _16_BIT = "16 bit"
    _16F_BIT = "16f bit"
    UNDEFINED = "undefined"


class VideoCodec(str, Enum):
    MPEG_2 = "MPEG-2"
    H_264 = "H.264"
    H_265 = "H.265"
    AVC_I_50 = "AVC-I 50"
    AVC_I_100 = "AVC-I 100"
    JPEG_2000 = "J2K"
    TICO = "TICO"
    JPEG_XS = "JPEG XS"  # VideoIPath 2025.4+
    UNDEFINED = "Undefined"


class EntropyEncoding(str, Enum):
    CAVLC = "CAVLC"
    CABAC = "CABAC"


class AudioCodec(str, Enum):
    MPEG_1_LAYER_2 = "MPEG-1 Layer 2"
    AAC_LC = "AAC_LC"
    AAC_HE = "AAC_HE"
    SMPTE_302M = "SMPTE 302M"
    DOLBY_E = "Dolby E"
    DOLBY_DIGITAL = "Dolby Digital"
    UNDEFINED = "undefined"


class RateEnumMPEG1Layer2(int, Enum):
    _32 = 32
    _48 = 48
    _56 = 56
    _64 = 64
    _80 = 80
    _96 = 96
    _112 = 112
    _128 = 128
    _160 = 160
    _192 = 192
    _224 = 224
    _256 = 256
    _320 = 320
    _384 = 384


class RateEnumAAC(int, Enum):
    _16 = 16
    _20 = 20
    _24 = 24
    _28 = 28
    _32 = 32
    _40 = 40
    _48 = 48
    _56 = 56
    _64 = 64
    _80 = 80
    _96 = 96
    _112 = 112
    _128 = 128
    _160 = 160
    _192 = 192
    _224 = 224
    _256 = 256


class RateEnumDolbyDigital(int, Enum):
    _40 = 40
    _48 = 48
    _56 = 56
    _64 = 64
    _80 = 80
    _96 = 96
    _112 = 112
    _128 = 128
    _160 = 160
    _192 = 192
    _224 = 224
    _256 = 256
    _320 = 320
    _384 = 384
    _448 = 448
    _512 = 512
    _576 = 576
    _640 = 640


SMPTE_302M_FIXED_RATE = 64


# Enums 2110 Video
class BitDepthEnum(str, Enum):
    _8_BIT = "8 bit"
    _10_BIT = "10 bit"
    _12_BIT = "12 bit"
    _16_BIT = "16 bit"
    _16F_BIT = "16f bit"
    UNDEFINED = "undefined"


class ColorimetryEnum(str, Enum):
    BT601 = "BT601"
    BT709 = "BT709"
    BT2020 = "BT2020"
    BT2100 = "BT2100"
    ST2065_1 = "ST2065-1"  # VideoIPath 2026.4+, server only (not offered by the GUI editor)
    ST2065_3 = "ST2065-3"  # VideoIPath 2026.4+, server only (not offered by the GUI editor)
    XYZ = "XYZ"  # VideoIPath 2026.4+, server only (not offered by the GUI editor)
    UNSPECIFIED = "UNSPECIFIED"  # VideoIPath 2026.4+, server only (not offered by the GUI editor)
    UNDEFINED = "undefined"


class ExactFramerateEnum(str, Enum):
    _23_98 = "24000/1001"  # VideoIPath 2025.4+, server only (not offered by the GUI editor)
    _24000_1001 = "24000/1001"  # noqa: PIE796 - intentional alias of _23_98
    _24 = "24"
    _25 = "25"
    _29_97 = "30000/1001"
    _30000_1001 = "30000/1001"  # noqa: PIE796 - intentional alias of _29_97
    _30 = "30"
    _47_95 = "48000/1001"  # VideoIPath 2025.4+, server only (not offered by the GUI editor)
    _48000_1001 = "48000/1001"  # noqa: PIE796 - intentional alias of _47_95
    _48 = "48"  # VideoIPath 2025.4+, server only (not offered by the GUI editor)
    _50 = "50"
    _59_94 = "60000/1001"
    _60000_1001 = "60000/1001"  # noqa: PIE796 - intentional alias of _59_94
    _60 = "60"
    UNDEFINED = "undefined"


class PackedModeEnum(str, Enum):
    # _2110BPM = "2110BPM"
    # _2110GPM = "2110GPM"
    GPM_GENERAL_PACKING_MODE = "2110GPM"
    BLOCK_PACKING_MODE = "2110BPM"
    UNDEFINED = "undefined"


class ResolutionEnum(str, Enum):
    _480I = "480i"
    _576I = "576i"
    _720P = "720p"
    _1080I = "1080i"
    _1080P = "1080p"
    _2160P = "2160p"
    _1080P_2K = "1080p 2k"  # VideoIPath 2025.4+, server only (not offered by the GUI editor)
    _2160P_4K = "2160p 4k"  # VideoIPath 2025.4+, server only (not offered by the GUI editor)
    UNDEFINED = "undefined"


class SamplingEnum(str, Enum):
    _4_2_0 = "4:2:0"
    _4_2_2 = "4:2:2"
    _4_4_4 = "4:4:4"
    UNDEFINED = "undefined"


class TcsEnum(str, Enum):
    SDR = "SDR"
    PQ = "PQ"
    HLG = "HLG"
    SLOG3 = "SLOG3"
    LINEAR = "LINEAR"  # VideoIPath 2026.4+, server only (not offered by the GUI editor)
    UNSPECIFIED = "UNSPECIFIED"  # VideoIPath 2026.4+, server only (not offered by the GUI editor)
    UNDEFINED = "undefined"


class TpEnum(str, Enum):
    NARROW = "2110TPN"
    NARROW_LINEAR = "2110TPNL"
    WIDE = "2110TPW"
    UNDEFINED = "undefined"


class BitDepth2110AudioEnum(str, Enum):
    L16 = "L16"
    L20 = "L20"
    L24 = "L24"
    L32 = "L32"
    AM824 = "AM824"


class SampleRate2210AudioEnum(int, Enum):
    _44100HZ = 44100
    _48000HZ = 48000
    _96000HZ = 96000


# --- Sub Models ---
class ProfileBaseModel(BaseModel):
    """Base for all profile models.

    The server stores more fields than the model types, and they differ between
    VideoIPath versions. ``update`` replaces the whole profile on the server, so
    unknown fields are kept (``extra="allow"``) and sent back unchanged.
    Fields whose server key differs from the Python name are mapped via ``alias``;
    the Python name stays usable for construction.
    Only the value limits the server enforces are validated; the GUI limits are
    narrower, but the API stores values outside them, and reading must not fail.
    Assignments are validated too, so ``profile.mpegVideo.videoCodec = "JPEG XS"`` becomes
    ``VideoCodec.JPEG_XS`` and an invalid value fails at the assignment.
    An assignment by server key (``profile.constraints.qos``) sets the typed field. An assignment
    to a name that is neither a field nor an untyped field the server returned raises, so a typo
    is not sent to the server; new untyped fields can be passed when the model is built.
    """

    model_config = ConfigDict(extra="allow", validate_by_name=True, validate_by_alias=True, validate_assignment=True)

    def __setattr__(self, name: str, value: Any) -> None:
        fields = type(self).model_fields
        if name not in fields:
            aliases = {field.alias: field_name for field_name, field in fields.items() if field.alias}
            if name in aliases:
                name = aliases[name]
            elif not name.startswith("_") and name not in (self.model_extra or {}):
                raise ValueError(
                    f'"{type(self).__name__}" object has no field "{name}". '
                    "New untyped fields can be passed when the model is built, e.g. via model_validate()."
                )
        super().__setattr__(name, value)


class AlarmOptions(ProfileBaseModel):
    reportDriverAlarms: bool = Field(
        default=False, description="'No contact' device alarms"
    )  # General / Templates and alarms
    includeParentModules: bool = Field(default=False, description="Include parent module alerts")  # ...
    reportDisabledDrivers: bool = Field(default=False, description="Disabled device drivers")  # ...
    ignoreAlarmsOnCreate: bool = Field(default=False, description="Ignore alarms on create")  # Network / Routing
    ignoreAlarmsOnReroute: bool = Field(default=False, description="Ignore alarms on reroute")  # ...


class MetricOptions(ProfileBaseModel):
    detectFlowLoss: bool = Field(default=False, description="Raise flow loss alarm")  # Templates and alarms


class ConstraintSets(ProfileBaseModel):
    useConstraintSets: bool = Field(default=False, description="Use constraint sets")
    mainFormatsOpt1: list[str] = Field(default=[], description="MainFormats: Constrainer set 1")
    mainFormatsOpt2: list[str] = Field(default=[], description="MainFormats: Constrainer set 2")
    spareFormatsOpt1: list[str] = Field(default=[], description="SpareFormats: Constrainer set 1")
    spareFormatsOpt2: list[str] = Field(default=[], description="SpareFormats: Constrainer set 2")


class RoutingOptions(ProfileBaseModel):
    preferReuseMcPath: bool = Field(default=True, description="Prefer reuse of multicast path")


class Constraints(ProfileBaseModel):
    VLANSeparation: VLANSeparationEnum = Field(
        default=VLANSeparationEnum.NONE, alias="vlanSeparation", description="VLAN Separation"
    )
    VLANPriority: VLANPriorityEnum = Field(
        default=VLANPriorityEnum.USE_CARD_SETTINGS, alias="vlanPriority", description="VLAN Priority"
    )
    # Any DSCP bit string is stored; values outside QOSEnum are kept as strings.
    QOS: QOSEnum | str = Field(
        default=QOSEnum.CS0_00000000, alias="qos", union_mode="left_to_right", description="Quality of Service"
    )


class DefaultUdpPorts(ProfileBaseModel):
    main: int = Field(ge=1, le=65535, description="Main UDP port")
    spare: int = Field(ge=1, le=65535, description="Spare UDP port")


class DefaultTxVlans(ProfileBaseModel):
    main: int = Field(ge=1, le=4096, description="Main TX VLAN")
    spare: int = Field(ge=1, le=4096, description="Spare TX VLAN")


class DefaultMCPools(ProfileBaseModel):
    main: str = Field(default="", description="Main Multicast pool")
    spare: str = Field(default="", description="Spare Multicast pool")


class Sips(ProfileBaseModel):
    launchBuffer: int | float = Field(default=0, description="Launch buffer")
    preBuffer: int | float = Field(default=0, description="Pre-buffering")


class RedundancyControl(ProfileBaseModel):
    enable: bool = Field(default=False, description="Enable 'Redundancy controller' under Protection Tab.")
    initWaitTime: int = Field(default=30000)
    confirmTime: int = Field(default=5000)
    waitTime: int = Field(default=30000)
    waitBackoffFactor: int | float = Field(default=2)
    maxWaitTimeFactor: int = Field(default=20)
    waitRandomnessFactor: int | float = Field(default=1)
    severityTriggerLevel: SeverityTriggerLevel = Field(
        default=SeverityTriggerLevel.MINOR, description="Severity trigger level"
    )
    saTriggerLevel: SaTriggerLevel = Field(default=SaTriggerLevel.FULL, description="Service affecting trigger level")
    includeAlarmsOnCommonTailNodes: bool = Field(default=False, description="Include alarms on common tail nodes")
    # Not stored by VideoIPath 2024.4+ (unknown key, dropped by the server); kept for older versions.
    ignoreCommonTailNodes: bool = Field(default=False, description="Ignore common tail nodes")


class MbbOptions(ProfileBaseModel):
    waitTimeMillis: int = Field(ge=0, le=10000, default=1000, description="Wait time (milliseconds)")


class MpegVideo(ProfileBaseModel):
    videoCodec: VideoCodec = Field(default=VideoCodec.H_264, description="Video codec")
    videoDepth: VideoDepth = Field(default=VideoDepth._8_BIT, description="Video sample depth")
    subSampling: SubSampling = Field(default=SubSampling._4_2_2, description="Chroma subsampling")
    gopStruct: GopStruct = Field(default=GopStruct.AUTOMATIC, description="GOP structure")
    entropyEncoding: EntropyEncoding = Field(default=EntropyEncoding.CAVLC, description="Entropy encoding")
    gopSize: int = Field(default=30, description="GOP size")


class Smpte2110CfgAudio(ProfileBaseModel):
    bitDepth: BitDepth2110AudioEnum = Field(default=BitDepth2110AudioEnum.L24, description="Bit depth")
    frameSize: None | int = Field(default=None, description="Samples per frame")  # New GUI-Profile Default: None
    linkOffset: None | int = Field(default=None, description="Link offset (us)")  # New GUI-Profile Default: None
    nChannels: int = Field(default=2, description="Number of channels")
    sampleRate: SampleRate2210AudioEnum | int = Field(
        default=SampleRate2210AudioEnum._48000HZ, union_mode="left_to_right", description="Sampling rate"
    )


class Smpte2110CfgVideo(ProfileBaseModel):
    bitDepth: BitDepthEnum = Field(default=BitDepthEnum._10_BIT, description="Bit depth")
    colorimetry: ColorimetryEnum = Field(default=ColorimetryEnum.BT709, description="Colorimetry")
    exactFramerate: ExactFramerateEnum = Field(default=ExactFramerateEnum._25, description="Framerate")
    packedMode: PackedModeEnum = Field(default=PackedModeEnum.GPM_GENERAL_PACKING_MODE, description="Packing mode")
    resolution: ResolutionEnum = Field(default=ResolutionEnum._1080I, description="Resolution")
    sampling: SamplingEnum = Field(default=SamplingEnum._4_2_2, description="Sub sampling")
    tcs: TcsEnum = Field(default=TcsEnum.SDR, description="Transfer characteristic system (TCS)")
    tp: TpEnum = Field(default=TpEnum.NARROW_LINEAR, description="Media type parameter (TP)")


class Smpte2110Cfg(ProfileBaseModel):
    ptpDomain: int = Field(default=0, description="PTP domain")
    rtpPayloadType: int = Field(default=96, description="RTP payload type")
    video: Smpte2110CfgVideo = Field(default_factory=Smpte2110CfgVideo)
    audio: Smpte2110CfgAudio = Field(default_factory=Smpte2110CfgAudio)


class AudioPair(ProfileBaseModel):
    codec: AudioCodec = Field(default=AudioCodec.MPEG_1_LAYER_2, description="Codec")
    enabled: bool = Field(default=False, alias="enable", description="Enable")
    rate: int | RateEnumMPEG1Layer2 | RateEnumAAC | RateEnumDolbyDigital = Field(
        description="Bitrate (Kbit/s)", default=384
    )  # New GUI-Profile Default: 384

    # The rate per codec is a GUI limit (see gui_limits.py); the server stores any integer.


class AudioCfg(ProfileBaseModel):
    p1: AudioPair = Field(default_factory=AudioPair, description="Audio pair 1")
    p2: AudioPair = Field(default_factory=AudioPair, description="Audio pair 2")
    p3: AudioPair = Field(default_factory=AudioPair, description="Audio pair 3")
    p4: AudioPair = Field(default_factory=AudioPair, description="Audio pair 4")
    p5: AudioPair = Field(default_factory=AudioPair, description="Audio pair 5")
    p6: AudioPair = Field(default_factory=AudioPair, description="Audio pair 6")
    p7: AudioPair = Field(default_factory=AudioPair, description="Audio pair 7")
    p8: AudioPair = Field(default_factory=AudioPair, description="Audio pair 8")


# --- Main Model / Super Profile ---
class SuperProfile(ProfileBaseModel):
    # Values as read from the server (API keys), set by the Profile API. The GUI limits are only
    # checked for values changed since; ``model_copy`` keeps them, so a clone is checked the same way.
    _read_values: dict[str, Any] | None = PrivateAttr(default=None)

    # (GUI HIDDEN)
    timestamp: int = 0
    type: str = "profile"
    # GENERAL
    # - Meta
    active: bool = Field(default=True, description="Active")
    hidden: bool = Field(default=False, description="Hide profile for manual connection")
    name: str = Field(default="", description="Profile name")
    description: str = Field(default="", description="Description")
    tags: list[str] = []
    # - Templates and alarms
    alarmTemplate: None | AlarmTemplate | str = Field(
        default=None, union_mode="left_to_right", description="Alarm template"
    )  # New GUI-Profile Default: None (Instead of AlarmTemplate.NONE)
    alarmGroupTemplate: None | AlarmGroupTemplate | str = Field(
        default=None, union_mode="left_to_right", description="Alarm group template"
    )  # New GUI-Profile Default: None (Instead of AlarmGroupTemplate.NONE)
    alarmOptions: AlarmOptions = Field(default_factory=AlarmOptions)
    metricOptions: MetricOptions = Field(default_factory=MetricOptions)  # also in Network!
    # NETWORK
    # - Constraints
    formats: list[str] = Field(default=[], description="Allowed formats (optional)")
    maxBand: float | int = Field(default=20, description="Maximum IP bandwidth (Mbit/s)")
    doIngressPolice: bool = Field(default=False, description="Configure ingress policy")
    # - Constraint sets
    constraintSets: ConstraintSets = Field(default_factory=ConstraintSets)
    # - Routing
    routingOptions: RoutingOptions = Field(default_factory=RoutingOptions)
    # - Ethernet/IP
    constraints: Constraints = Field(default_factory=Constraints)
    ttl: int = Field(default=20, description="Time to live")
    defaultUdpPorts: DefaultUdpPorts | None = Field(default=None, description="Assign Default UDP ports")
    defaultTxVlans: DefaultTxVlans | None = Field(default=None, description="Assign Default TX VLANs")
    defaultMCPools: DefaultMCPools | None = Field(default=None, description="Assign Default Multicast pools")
    # - Transport Stream
    tsband: float | int = Field(default=10, description="TS bandwidth (Mbit/s)")
    packets: int = Field(default=7, description="TS packets per frame")
    packetLen: PacketLen | int = Field(
        default=PacketLen._188, union_mode="left_to_right", description="TS packets length (bytes)"
    )
    ipband: float | int = Field(
        default=15, description="IP bandwidth (Mbit/s)"
    )  # New GUI-Profile Default: 15. Float for backward compatibility
    keepSendersEnabled: bool = Field(default=False, description="Keep senders enabled")
    # PROTECTION
    # - Mode
    protection: Protection = Field(default=Protection.NONE)
    sips: Sips = Field(default_factory=Sips, description="Pre-buffering and Launch buffer")
    # - Redundancy controller
    redundancyControl: RedundancyControl = Field(default_factory=RedundancyControl)
    # - Make-Before-Break
    mbbOptions: MbbOptions = Field(default_factory=MbbOptions, description="Make-Before-Break")
    # - FEC
    fecs: FecsEnum = Field(default=FecsEnum.NONE, description="Mode")
    fecc: int = Field(default=4, description="Columns (L)")
    fecr: int = Field(default=4, description="Rows (D)")
    overhead: int | float = Field(default=0, description="Overhead (%)")
    fecsk: bool = Field(default=False, description="Skew")

    # CODEC
    # - Video
    mpegVideo: MpegVideo = Field(default_factory=MpegVideo, description="Video")
    # - Audio
    audioCfg: AudioCfg = Field(default_factory=AudioCfg, description="Audio")

    # - SMPTE2110
    smpte2110Cfg: Smpte2110Cfg = Field(default_factory=Smpte2110Cfg, description="SMPTE2110")
    # CUSTOM
    custom: dict = {}


# --- Main Model ---
class Profile(SuperProfile):
    # (GUI HIDDEN)
    id: None | str = Field(default=None, alias="_id")
    vid: None | str = Field(default=None, alias="_vid")
    rev: None | str = Field(default=None, alias="_rev")

    @classmethod
    def create(cls, name: str):
        """
        Create a new Profile object with a unique ID and VID.
        """
        id = generate_uuid_4()
        vid = f"_: {id}"
        return cls(_id=id, _vid=vid, name=name)
