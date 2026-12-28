"""Topping 多机型 16 字节 HID 协议编解码、命令定义与多帧拼包器。

统一支持共享 16 字节 Shifted-Frame 帧格式（SOF 0x22 0x33 / EOF 0x66 0x77 / Modbus CRC-16）的
全部拓品桌面机型：
- DX1 II (Next v2 0xC0 + 麦克风/VU + Legacy 兼容)
- DX5 II / DX5 II 2000 (45/52 帧 getSettings + 实时 VU + PEQ + Crossfeed)
- E50 II (49 帧 getSettings + 分段非均匀音量 + PEQ)
- DX9 Discrete (56 帧 getSettings + 实时 VU + PEQ + Crossfeed)
- D900 (51 帧 getSettings + -99..+8 dB 音量 + 实时 VU + PEQ + Crossfeed)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, IntFlag
import math
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union


# ---------------------------------------------------------------------------
# 协议基础常量与帧类型枚举
# ---------------------------------------------------------------------------

TOPPING_VID = 0x152A  # 5418
TOPPING_PID = 0x8750  # 34640
DX1II_PID = TOPPING_PID
DX1II_USAGE_PAGE = 0xFF00
DX1II_USAGE = 0x0001
DX1II_REPORT_LEN = 17  # 1 byte reportId (0x00) + 16 byte payload

FRAME_HEADER = b"\x22\x33"
FRAME_TAIL = b"\x66\x77"
VU_HEADER = b"VU"  # 0x56 0x55

VOLUME_RAW_MIN = 0
VOLUME_RAW_MAX = 990
VOLUME_STEP_BOUNDARY_RAW = 890  # -10.0 dB
DEFAULT_ANALOG_VOLUME_RAW = 670  # -32 dB

WEB_FEATURE_UNSUPPORTED = 64   # 0x40
WEB_FEATURE_LEGACY = 128       # 0x80
WEB_FEATURE_NEXT = 192         # 0xC0


class ProtocolType(IntEnum):
    """Topping HID 16 字节帧 protocolType 枚举。"""

    READ_NACK = 16   # 0x10
    READ_ACK = 17    # 0x11
    R_ACK = 31       # 0x1F
    WRITE_NACK = 32  # 0x20
    WRITE_ACK = 33   # 0x21
    W_ACK = 47       # 0x2F


VALID_MIC_VU_PROTOCOLS = frozenset({
    ProtocolType.READ_NACK,
    ProtocolType.READ_ACK,
    ProtocolType.R_ACK,
    ProtocolType.WRITE_NACK,
})


class Cmd(IntEnum):
    """Topping DX1 II 及通用协议命令字定义。"""

    # 通用 / 系统 / PEQ
    CONNECT_STATE = 0x1101           # 4353
    UPLOAD = 0x1106                  # 4358 - 机内 PEQ 配置上传
    SAMPLING = 0x1107                # 4359
    DATA_MUTE = 0x1109               # 4361
    DELETE_CONFIG = 0x110A           # 4362
    DOWNLOAD_SINGLE_CONFIG = 0x110B  # 4363
    RENAME_CONFIG_INDEX = 0x110C     # 4364
    RENAME_CONFIG_NAME = 0x110D      # 4365
    SWITCH_MCU_CONFIG = 0x110E       # 4366 (-1=OFF, 0..N=EQ1..N)
    SHUTDOWN_STATE = 0x1111          # 4369
    EQ_UI = 0x1112                   # 4370
    HEARTBEAT = 0x111A               # 4378
    EQ_PREVIEW = 0x111B              # 4379
    EQ_PREVIEW_STATE = 0x111C        # 4380
    VU_CAPABILITIES = 0x111E         # 4382 (CRC)
    VU_SUBSCRIPTION = 0x111F         # 4383 (CRC)
    VU_STATUS = 0x1120               # 4384 (CRC; 同时用于 Gen2 agreementConfig)

    HARDWARE_VERSION = 0x1201        # 4609
    SOFTWARE_VERSION = 0x1202        # 4610
    DEVICE_ID = 0x1203               # 4611
    EQ_ENABLE_STATE = 0x1204         # 4612
    EQ_CURRENT_CONFIG = 0x1206       # 4614
    USB_SERIAL = 0x1207              # 4615

    # DX1 II Next & Legacy 命令
    STATE = 0x7100                   # 28928 (1=working, 2=standby)
    LEGACY_MUTE = 0x7200             # 29184
    FILTER = 0x7300                  # 29440 (0..7 -> F-1..F-8)
    LEGACY_OUTPUT_SWITCH = 0x7400    # 29696 (0=HP, 1=LO, 2=ALL)
    GAIN = 0x7500                    # 29952 (0=low, 1=high)
    LEGACY_VOLUME_BASE = 0x7600      # 30208 (+1=HP, +2=LO, +3=ALL)
    SCENE_SAVE = 0x7700              # 30464 (1..3 -> C1..C3)
    SCENE_CALL = 0x7800              # 30720 (1..3 -> C1..C3)
    AUTO_STANDBY = 0x7900            # 30976
    BRIGHTNESS = 0x7A00              # 31232
    INPUT = 0x7B00                   # 31488 (0=usb, 1=opt)
    OPT_INPUT_MODE = 0x7C00          # 31744 (0=d-1, 1=d-2)
    AUTO_SCREEN_OFF = 0x7D00         # 32000 (Legacy 中同号为 eqFollow)
    LEGACY_VOLUME_FOLLOW = 0x7E00    # 32256
    FACTORY_RESET = 0x7F00           # 32512

    LEGACY_LINEOUT_MODE = 0x8101     # 33025
    REMOTE_DISABLE = 0x8102          # 33026 (0=启用, 1=禁用)
    OPT_ACTIVE = 0x8103              # 33027
    USB_ACTIVE = 0x8104              # 33028
    UAC_VERSIONS = 0x8105            # 33029
    PEQ_FACTORY_RESET = 0x8106       # 33030
    WEB_FEATURE_FLAG = 0x8107        # 33031
    LEGACY_CHANNEL_BALANCE = 0x8108  # 33032
    DISPLAY_MODE = 0x8109            # 33033 (0=volume, 1=sampleRate)
    OUTPUT_STATE = 0x810A            # 33034 (12 帧输出/音量/静音/快照)
    ANALOG_BALANCE = 0x810B          # 33035 (-19..+19)
    OPT_BALANCE = 0x810C             # 33036 (-19..+19)
    CYCLE_RANGE = 0x810D             # 33037 (7 帧循环范围)
    REMOTE_ARROW = 0x810E            # 33038 (0=input, 1=mediaTrack)
    REMOTE_MUTE = 0x810F             # 33039 (0=mute, 1=mediaPlayPause, 2=adaptive)
    MIC_VOLUME = 0x8110              # 33040 (0..100, CRC)
    MIC_MUTE = 0x8111                # 33041 (0/1, CRC)
    MIC_STATE = 0x8112               # 33042 (4 帧麦克风状态, CRC)

    KNOB_SINGLE = 0x8200             # 33280
    KNOB_DOUBLE = 0x8300             # 33536
    KNOB_EVENT = 0x8400              # 33792 (写 1=single, 2=double; 读能力掩码)


class CmdGen2(IntEnum):
    """Topping Gen2 系列（DX5 II / E50 II / DX9 Discrete / D900）共用 0x71xx 命令字。"""

    POWER_ON = 0x7101                # 28929 (1=on, 0=standby)
    VOLUME = 0x7102                  # 28930
    MUTE = 0x7103                    # 28931 (0=unmuted, 1=muted)
    INPUT_TYPE = 0x7104              # 28932
    OUTPUT_TYPE = 0x7105             # 28933
    AUDIO_BLUETOOTH = 0x7106         # 28934
    BLUETOOTH_APTX = 0x7107          # 28935
    REMOTE = 0x7108                  # 28936 (1=enabled, 0=disabled)
    UAC_MODE = 0x7109                # 28937
    SCREEN_BRIGHTNESS = 0x710A       # 28938
    FACTORY_RESET = 0x710B           # 28939
    GET_SETTINGS = 0x710C            # 28940 (多帧全量状态快照)
    PCM_FILTER = 0x710D              # 28941
    LINE_MODE = 0x710E               # 28942 (0=preamp, 1=dac)
    GET_SAMPLING = 0x710F            # 28943
    DISABLE_CONTROLLER = 0x7110      # 28944
    CALL_C1 = 0x7111                 # 28945
    CALL_C2 = 0x7112                 # 28946
    HOME_PAGE = 0x7113               # 28947 (E50II 中为 bluetoothMode)
    THEME = 0x7114                   # 28948
    POWER_TRIGGER = 0x7115           # 28949
    BALANCE = 0x7116                 # 28950 (DX5II/DX9D/D900 平衡; signed 0.1dB, ±95)
    HEADPHONE_GAIN = 0x7117          # 28951 (DX5II/DX9D 增益; E50II/D900 输出电平 4V/5V)
    MULTIFUNCTION_KEY = 0x7118       # 28952 (E50II 中为 balance)
    LANGUAGE = 0x7119                # 28953 (E50II 中为 polarity)
    INPUT_MODE = 0x711A              # 28954 (E50II 中为 dsdFilter)
    INPUT_OPTION = 0x711B            # 28955 (E50II 中为 dimScreenTimeout)
    OUTPUT_OPTION = 0x711C           # 28956 (E50II 中为 residentDisplay)
    POLARITY = 0x711D                # 28957 (E50II 中为 autoPowerTimeout)
    VOLUME_STEP = 0x711E             # 28958
    VU_METER_LEVEL = 0x711F          # 28959
    VU_MODE = 0x7120                 # 28960
    VOLUME_MEMORY = 0x7121           # 28961
    PEQ_MEMORY = 0x7122              # 28962
    REMOTE_A_KEY = 0x7123            # 28963
    REMOTE_B_KEY = 0x7124            # 28964
    SPDIF_MODE = 0x7128              # 28968
    CROSSFEED_TYPE = 0x712B          # 28971 (0=convolution, 1=simple, 2=off)
    CROSSFEED_CONV = 0x712C          # 28972 (0=c1, 1=c2)
    CROSSFEED_SIMPLE = 0x712D        # 28973 (0..3=s1..s4)
    E50II_SAVE_C1 = 0x712E           # 28974 (E50 II)
    E50II_SAVE_C2 = 0x712F           # 28975 (E50 II)
    VU_DATA = 0x7130                 # 28976 (DX5II/DX9D/D900 实时 VU)
    FFT_DATA = 0x7131                # 28977
    PEQ_STATE = 0x7132               # 28978 (DX5II/DX9D/D900 PEQ 总开关)
    USB_SERIAL = 0x7133              # 28979
    HEARTBEAT = 0x7134               # 28980 (DX5II/DX9D/D900 心跳)
    SAVE_C1 = 0x7135                 # 28981 (DX5II/DX9D/D900 保存 C1)
    SAVE_C2 = 0x7136                 # 28982 (DX5II/DX9D/D900 保存 C2; E50II 心跳)
    E50II_VU = 0x7137                # 28983 (E50II 实时 VU; DX5II peqPreviewState)
    DIM_SCREEN_TIMEOUT = 0x713A      # 28986 (DX5II)
    DIM_SCREEN_TYPE = 0x713B         # 28987 (DX5II)
    TRIGGER_OUT = 0x713C             # 28988 (DX5II)
    MULTIFUNCTION_DOUBLE_KEY = 0x713D  # 28989 (DX5II)
    REMOTE_MUTE_MODE = 0x713E        # 28990 (DX5II)
    D900_PEQ_INDEX = 0x7149          # 29001 (D900 PEQ 槽位 0..9)


CRC_REQUIRED_CMDS = frozenset({
    Cmd.MIC_VOLUME,
    Cmd.MIC_MUTE,
    Cmd.MIC_STATE,
    Cmd.VU_CAPABILITIES,
    Cmd.VU_SUBSCRIPTION,
    Cmd.VU_STATUS,
})


class OutputBit(IntFlag):
    """DX1 II Next 输出路由位掩码。"""

    LO = 1
    HP = 2
    OPT = 4
    ALL = 7


class OutputFrameIndex(IntEnum):
    """DX1 II 0x810A (12 帧) 帧序号定义（1-based）。"""

    PROTOCOL = 1
    STATE = 2
    HP_VOLUME = 3
    LO_VOLUME = 4
    LO_HP_VOLUME = 5
    OPT_VOLUME = 6
    MUTE = 7
    SNAPSHOT_STATE = 8
    SNAPSHOT_HP_VOLUME = 9
    SNAPSHOT_LO_VOLUME = 10
    SNAPSHOT_LO_HP_VOLUME = 11
    SNAPSHOT_OPT_VOLUME = 12


class CycleFrameIndex(IntEnum):
    """DX1 II 0x810D (7 帧) 帧序号定义（1-based）。"""

    PROTOCOL = 1
    OUTPUT = 2
    FIXED_OUTPUT = 3
    PEQ_ROUTE = 4
    FILTER = 5
    EQ = 6
    SCENE = 7


CYCLE_MAX_MASKS = {
    "output": 127,
    "fixed_output": 7,
    "peq_route": 7,
    "filter": 255,
    "eq": 15,
    "scene": 7,
}

CYCLE_GROUP_FRAME_MAP = {
    "output": CycleFrameIndex.OUTPUT,
    "fixed_output": CycleFrameIndex.FIXED_OUTPUT,
    "peq_route": CycleFrameIndex.PEQ_ROUTE,
    "filter": CycleFrameIndex.FILTER,
    "eq": CycleFrameIndex.EQ,
    "scene": CycleFrameIndex.SCENE,
}

CYCLE_GROUP_ALIASES = {
    "output": "output",
    "fixed_output": "fixed_output",
    "fixedOutput": "fixed_output",
    "peq_route": "peq_route",
    "peqRoute": "peq_route",
    "filter": "filter",
    "eq": "eq",
    "scene": "scene",
}

DEVICE_UI_STATES: Tuple[str, ...] = (
    "boot",
    "working",
    "standby",
    "config",
    "save",
    "factoryReset",
    "error",
    "version",
    "eqFactory",
    "irTest",
    "irTestPower",
    "screenOff",
)

KNOB_ACTION_TO_CODE = {
    "input": 1,
    "brightness": 2,
    "filter": 3,
    "output": 4,
    "eq": 5,
    "gain": 6,
    "scene": 7,
    "displayOff": 8,
    "mute": 9,
    "none": 10,
    "mediaPlayPause": 11,
    "mediaNext": 12,
    "mediaPrevious": 13,
    "displayMode": 14,
    "peqRoute": 15,
    "volumeLink": 16,
    "controlTarget": 17,
}
CODE_TO_KNOB_ACTION = {v: k for k, v in KNOB_ACTION_TO_CODE.items()}

AUTO_SCREEN_OFF_VALUES: Tuple[Union[int, str], ...] = (5, 10, 30, 60, "off")
AUTO_STANDBY_TO_RAW = {1: 5, 5: 0, 10: 1, "off": 4}
RAW_TO_AUTO_STANDBY: dict[int, Union[int, str]] = {5: 1, 0: 5, 1: 10, 4: "off"}
REMOTE_ARROW_TO_RAW = {"input": 0, "mediaTrack": 1}
REMOTE_MUTE_TO_RAW = {"mute": 0, "mediaPlayPause": 1, "adaptive": 2}
PEQ_ROUTE_TO_CODE = {"analog": 0, "opt": 1, "both": 2}
CODE_TO_PEQ_ROUTE = {0: "analog", 1: "opt", 2: "both"}

VU_SAMPLE_RATES = (0, 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000)
VU_VALID_FORMATS = frozenset({0, 1, 2, 3, 4, 5, 6, 7, 8, 15})
VU_ACTIVE_FORMATS = frozenset({1, 2, 3, 4, 5, 6})

# Gen2 采样率码表（DX5 II / DX9D / D900 / E50 II 通用）
GEN2_SAMPLE_RATE_TABLE: Tuple[int, ...] = (
    0,
    44100,
    48000,
    88200,
    96000,
    176400,
    192000,
    352800,
    384000,
    705600,
    768000,
    2822400,
    5644800,
    11289600,
    22579200,
    45158400,
    49152000,
)

# Gen2 枚举映射表
DX5II_INPUT_CODES = ("usb", "opt", "coax", "bt")
DX5II_OUTPUT_CODES = ("all", "hp_all", "line_all", "hp_single", "hp_balanced", "line_single", "line_balanced")
DX5II_KNOB_CODES = (
    "input_select", "output_select", "home_select", "brightness",
    "screen_off", "mute", "peq_select", "power_trigger",
    "pcm_filter", "headphone_gain", "peq_toggle", "crossfeed_type",
    "crossfeed_config", "play_pause", "previous_track", "next_track",
)
DX5II_BT_MODE_CODES = ("off", "always", "input_only")
E50II_BT_MODE_CODES = ("always", "input_only", "off")
E50II_OUTPUT_CODES = ("rca", "trs", "both")
FLAGSHIP_INPUT_CODES = ("usb", "opt1", "opt2", "coax1", "coax2", "aes", "iis", "bt")
DX9D_OUTPUT_CODES = (
    "all", "line_all", "pre_all", "hp_all",
    "line_rca", "line_xlr", "pre_rca", "pre_xlr",
    "hp_635", "hp_44", "hp_xlr4",
)
D900_OUTPUT_CODES = ("dac", "pre", "all")
CROSSFEED_TYPE_CODES = ("convolution", "simple", "off")
CROSSFEED_CONV_CODES = ("c1", "c2")
CROSSFEED_SIMPLE_CODES = ("s1", "s2", "s3", "s4")
POWER_TRIGGER_CODES = ("signal", "trigger12v", "off")
HOME_PAGE_CODES = ("normal", "vu", "fft")
DX5II_LINE_OUTPUT_IDS = frozenset({"line_all", "line_single", "line_balanced"})
DX9D_LINE_OUTPUT_IDS = frozenset({"line_all", "line_rca", "line_xlr"})


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class HidFrame:
    """解码后的 16 字节 Topping 命令帧。"""

    cmd: int
    data: int
    protocol_type: int
    total_frame_len: int
    cur_frame: int
    report_id: int = 0
    crc_valid: bool = False


@dataclass(frozen=True)
class VuChannelReading:
    """单通道实时 VU 帧读数。"""

    state: int
    peak: int
    db: float
    height: float
    overload: bool
    muted: bool


@dataclass(frozen=True)
class VuFrame:
    """解码后的 DX1 II 'VU' 实时 3 通道电平帧。"""

    sequence: int
    context: int
    subscribed: bool
    source: str
    playback_format: int
    mic_format: int
    channels: Tuple[VuChannelReading, VuChannelReading, VuChannelReading]


@dataclass(frozen=True)
class OutputSnapshotRestore:
    valid: bool
    output_mask: int
    volume_linked: bool
    control_target: str
    analog_muted: bool
    opt_muted: bool
    hp_volume: int
    lo_volume: int
    lo_hp_volume: int
    opt_volume: int


@dataclass(frozen=True)
class OutputStateData:
    protocol_version: int
    capabilities: int
    output_mask: int
    fixed_0db: bool
    volume_linked: bool
    control_target: str
    peq_route: str
    hp_volume: int
    lo_volume: int
    lo_hp_volume: int
    opt_volume: int
    analog_muted: bool
    opt_muted: bool
    fixed_restore_snapshot: OutputSnapshotRestore


@dataclass(frozen=True)
class CycleRangeData:
    protocol_version: int
    capabilities: int
    output: int
    fixed_output: int
    peq_route: int
    filter: int
    eq: int
    scene: int


@dataclass(frozen=True)
class MicStateData:
    version: int
    capabilities: int
    volume: int
    muted: bool
    gain_ready: bool
    physical_available: bool
    effective_gate: bool
    save_state: int
    sequence: int
    saved_volume: Optional[int]
    volume_clears_mute: bool
    opt_input_blocked: bool

    @property
    def supported(self) -> bool:
        return self.version == 1 and (self.capabilities & 31) == 31


@dataclass(frozen=True)
class PeqConfigInfo:
    name: str
    filter_num: int
    enabled_l: bool
    enabled_r: bool


@dataclass(frozen=True)
class Gen2SettingsSnapshot:
    """DX5 II / E50 II / DX9 Discrete / D900 通用全量状态快照（解码自 0x710C）。"""

    family: str
    powered: bool
    volume_db: float
    muted: bool
    input_source: str
    output_mode_id: str
    high_gain: bool = False
    output_level: str = "4V"
    line_mode: str = "preamp"
    pcm_filter: int = 0
    balance_steps: int = 0            # -19..+19 (每步 0.5 dB)
    brightness: int = 2               # 1..3 (或 4=自动)
    auto_screen_off: Union[int, str] = "off"
    auto_standby: Union[int, str] = "off"
    display_mode: str = "volume"
    remote_enabled: bool = True
    polarity: str = "normal"
    volume_step: str = "half_db"
    power_trigger: str = "signal"
    home_page: str = "normal"
    bluetooth_mode: str = "always"
    uac_mode: str = "uac2"
    opt_input_mode: int = 0
    crossfeed_type: str = "off"
    crossfeed_conv: str = "c1"
    crossfeed_simple: str = "s1"
    knob_single_action: str = "input_select"
    knob_double_action: str = "output_select"
    peq_enabled: Optional[bool] = None
    peq_slot: Optional[int] = None
    sample_rate: Optional[int] = None
    sample_format: Optional[str] = None
    device_name: Optional[str] = None
    software_version: Optional[str] = None
    uac2_version: Optional[str] = None


# ---------------------------------------------------------------------------
# CRC16 与基础帧编解码
# ---------------------------------------------------------------------------

def _js_round(value: float) -> int:
    return int(math.floor(value + 0.5))


def _s32(val: int) -> int:
    v = int(val) & 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def _s16(lo: int, hi: int) -> int:
    v = ((hi & 0xFF) << 8) | (lo & 0xFF)
    return v - 0x10000 if v >= 0x8000 else v


def crc16_modbus(data: bytes) -> int:
    """计算标准 Modbus CRC-16（初值 0xFFFF，多项式 0xA001）。"""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def is_zero_frame(raw: bytes) -> bool:
    if not raw:
        return True
    payload = raw[1:] if len(raw) == DX1II_REPORT_LEN else raw
    return not any(payload)


def encode_shifted_frame(
    cmd: int,
    data: int = 0,
    protocol_type: int = ProtocolType.READ_NACK,
    total_frame_len: int = 1,
    cur_frame: int = 1,
    include_crc: bool = False,
) -> bytes:
    """编码 16 字节 shifted-frame 负载（无前导 Report ID）。"""
    u32 = int(data) & 0xFFFFFFFF
    body = bytes((
        protocol_type & 0xFF,
        total_frame_len & 0xFF,
        cur_frame & 0xFF,
        (cmd >> 8) & 0xFF,
        cmd & 0xFF,
        (u32 >> 24) & 0xFF,
        (u32 >> 16) & 0xFF,
        (u32 >> 8) & 0xFF,
        u32 & 0xFF,
    ))
    crc = crc16_modbus(body) if include_crc else 0
    return (
        FRAME_HEADER
        + body
        + bytes(((crc >> 8) & 0xFF, crc & 0xFF))
        + FRAME_TAIL
        + b"\x00"
    )


def encode_hid_report(
    cmd: int,
    data: int = 0,
    protocol_type: int = ProtocolType.READ_NACK,
    total_frame_len: int = 1,
    cur_frame: int = 1,
    include_crc: Optional[bool] = None,
) -> bytes:
    """编码 17 字节标准 HID 输出报文（前导 Report ID 0x00 + 16 字节帧）。"""
    use_crc = (cmd in CRC_REQUIRED_CMDS) if include_crc is None else bool(include_crc)
    return b"\x00" + encode_shifted_frame(
        cmd=cmd,
        data=data,
        protocol_type=protocol_type,
        total_frame_len=total_frame_len,
        cur_frame=cur_frame,
        include_crc=use_crc,
    )


def encode_gen2_report(
    cmd: int,
    data: int = 0,
    protocol_type: int = ProtocolType.WRITE_NACK,
    *,
    family: str = "dx5ii",
    total_frame_len: int = 1,
    cur_frame: Optional[int] = None,
) -> bytes:
    """编码 DX5 II / E50 II / DX9D / D900 17 字节 HID 报文（自动填充 CRC-16 与 cur_frame）。"""
    if cur_frame is None:
        cur_frame = 1 if family == "e50ii" else 0
    return encode_hid_report(
        cmd=cmd,
        data=data,
        protocol_type=protocol_type,
        total_frame_len=total_frame_len,
        cur_frame=cur_frame,
        include_crc=True,
    )


def vu_peak_to_db(peak: int) -> float:
    if peak <= 0:
        return -60.0
    if peak >= 65535:
        return 0.0
    return max(-60.0, min(0.0, 20.0 * math.log10(peak / 65535.0)))


def vu_peak_to_height(peak: int) -> float:
    if peak <= 0:
        return 0.0
    db = 20.0 * math.log10(min(peak, 65535) / 65535.0)
    return max(0.0, min(1.0, (db + 60.0) / 60.0))


def vu_db_to_height(db: float) -> float:
    """将 -60..0 dBFS 转为 0..1 归一化电平条高度。"""
    if not math.isfinite(db) or db <= -60.0:
        return 0.0
    if db >= 0.0:
        return 1.0
    return max(0.0, min(1.0, (db + 60.0) / 60.0))


def decode_vu_frame(payload: bytes) -> Optional[VuFrame]:
    if len(payload) != 16:
        return None
    if payload[0] != 0x56 or payload[1] != 0x55 or payload[2] != 2:
        return None
    if payload[5] & 0xE0:
        return None
    expected_crc = (payload[14] << 8) | payload[15]
    if crc16_modbus(payload[:14]) != expected_crc:
        return None

    playback_fmt = (payload[13] >> 4) & 0x0F
    mic_fmt = payload[13] & 0x0F
    if playback_fmt not in VU_VALID_FORMATS or mic_fmt not in VU_VALID_FORMATS:
        return None

    channels = []
    for idx in range(3):
        ch_state = (payload[4] >> (2 * idx)) & 0x03
        peak = (payload[6 + 2 * idx] << 8) | payload[7 + 2 * idx]
        overload = bool(payload[5] & (1 << idx))
        muted = bool(payload[5] & (16 if idx == 2 else 8))
        fmt = mic_fmt if idx == 2 else playback_fmt
        if ch_state == 1 and fmt not in VU_ACTIVE_FORMATS:
            return None
        db = vu_peak_to_db(peak) if ch_state == 1 else -60.0
        height = vu_peak_to_height(peak) if ch_state == 1 else 0.0
        channels.append(
            VuChannelReading(
                state=ch_state,
                peak=peak,
                db=db,
                height=height,
                overload=overload,
                muted=muted,
            )
        )

    return VuFrame(
        sequence=payload[3],
        context=payload[12],
        subscribed=bool(payload[4] & 0x80),
        source="opt" if (payload[4] & 0x40) else "analog",
        playback_format=playback_fmt,
        mic_format=mic_fmt,
        channels=(channels[0], channels[1], channels[2]),
    )


def decode_frame(raw: bytes) -> Optional[Union[HidFrame, VuFrame]]:
    """解码收到的 16/17 字节 HID 报文。全零空帧与无效帧返回 None。"""
    if not raw:
        return None
    if len(raw) == DX1II_REPORT_LEN:
        report_id = raw[0]
        payload = raw[1:]
    else:
        report_id = 0
        payload = raw

    if len(payload) < 15 or not any(payload):
        return None

    if len(payload) == 16 and payload[0] == 0x56 and payload[1] == 0x55:
        return decode_vu_frame(payload)

    if payload[0] == 0x22 and payload[1] == 0x33:
        if payload[13] != 0x66 or payload[14] != 0x77:
            return None
        proto = payload[2]
        total = payload[3]
        cur = payload[4]
        cmd = (payload[5] << 8) | payload[6]
        data = (
            (payload[7] << 24)
            | (payload[8] << 16)
            | (payload[9] << 8)
            | payload[10]
        )
        crc_raw = (payload[11] << 8) | payload[12]
        crc_ok = (
            len(payload) == 16
            and payload[15] == 0
            and crc16_modbus(payload[2:11]) == crc_raw
        )
        return HidFrame(
            cmd=cmd,
            data=data,
            protocol_type=proto,
            total_frame_len=total,
            cur_frame=cur,
            report_id=report_id,
            crc_valid=crc_ok,
        )

    if len(payload) >= 16 and payload[1] == 0x22 and payload[2] == 0x33:
        if payload[14] != 0x66 or payload[15] != 0x77:
            return None
        proto = payload[3]
        total = payload[4]
        cur = payload[5]
        cmd = (payload[6] << 8) | payload[7]
        data = (
            (payload[8] << 24)
            | (payload[9] << 16)
            | (payload[10] << 8)
            | payload[11]
        )
        crc_raw = (payload[12] << 8) | payload[13]
        crc_ok = crc16_modbus(payload[3:12]) == crc_raw
        return HidFrame(
            cmd=cmd,
            data=data,
            protocol_type=proto,
            total_frame_len=total,
            cur_frame=cur,
            report_id=payload[0],
            crc_valid=crc_ok,
        )

    return None


# ---------------------------------------------------------------------------
# 各机型音量编解码
# ---------------------------------------------------------------------------

def normalize_volume_raw(raw: Union[int, float]) -> int:
    """DX1 II: 0..890 步长 10，895..990 步长 5。"""
    if not isinstance(raw, (int, float)) or not math.isfinite(raw):
        return VOLUME_RAW_MIN
    clamped = max(VOLUME_RAW_MIN, min(VOLUME_RAW_MAX, _js_round(float(raw))))
    if clamped <= VOLUME_STEP_BOUNDARY_RAW:
        return 10 * _js_round(clamped / 10.0)
    if clamped < 895:
        return VOLUME_STEP_BOUNDARY_RAW
    return 895 + 5 * _js_round((clamped - 895) / 5.0)


def volume_raw_to_db(raw: Union[int, float]) -> float:
    return normalize_volume_raw(raw) / 10.0 - 99.0


def volume_db_to_raw(db: float) -> int:
    if not isinstance(db, (int, float)) or not math.isfinite(db):
        return VOLUME_RAW_MIN
    clamped = max(-99.0, min(0.0, float(db)))
    if clamped <= -10.0:
        return normalize_volume_raw((_js_round(clamped) + 99) * 10)
    return normalize_volume_raw((_js_round(2.0 * clamped) / 2.0 + 99.0) * 10.0)


def format_volume_db(raw: Union[int, float], *, include_unit: bool = True) -> str:
    db = volume_raw_to_db(raw)
    if db.is_integer() and not (-10.0 < db < 0.0):
        text = f"{int(db)}"
    else:
        text = f"{db:.1f}"
    return f"{text} dB" if include_unit else text


def format_db_value(db: float, *, include_unit: bool = True) -> str:
    """通用浮点 dB 格式化（支持负值、0 与 D900 正增益 +dB）。"""
    val = round(float(db) * 2.0) / 2.0
    if abs(val) < 0.05:
        val = 0.0
    prefix = "+" if val > 0 else ""
    text = f"{prefix}{val:.1f}"
    return f"{text} dB" if include_unit else text


def step_volume_raw(raw: Union[int, float], delta_steps: int) -> int:
    cur = normalize_volume_raw(raw)
    steps = int(delta_steps)
    if steps == 0:
        return cur
    direction = 1 if steps > 0 else -1
    for _ in range(abs(steps)):
        cur_db = volume_raw_to_db(cur)
        step_db = 1.0 if (cur_db < -10.0 or (cur_db == -10.0 and direction < 0)) else 0.5
        nxt = volume_db_to_raw(cur_db + direction * step_db)
        if nxt == cur:
            break
        cur = nxt
    return cur


# DX5 II / DX9 Discrete: 衰减步进 (half_db: 0..198 -> 0..-99.0 dB; one_db: 0..99 -> 0..-99 dB)
def dx5ii_volume_db_to_raw(db: float, volume_step: str = "half_db") -> int:
    clamped = max(-99.0, min(0.0, round(float(db) * 2.0) / 2.0))
    if volume_step == "one_db":
        return max(0, min(99, _js_round(-clamped)))
    return max(0, min(198, _js_round(-clamped * 2.0)))


def dx5ii_volume_raw_to_db(raw: int, volume_step: str = "half_db") -> float:
    if volume_step == "one_db":
        v = max(0, min(99, int(raw)))
        return -float(v)
    v = max(0, min(198, int(raw)))
    return -(v / 2.0)


# E50 II: 分段非均匀音量 (0..100 -> 0..-50.0 dB by 0.5dB; 101..149 -> -51..-99 dB by 1.0dB)
def e50ii_volume_db_to_raw(db: float) -> int:
    clamped = max(-99.0, min(0.0, float(db)))
    if clamped >= -50.0:
        return max(0, min(100, _js_round(-2.0 * clamped)))
    return max(101, min(149, _js_round(-clamped + 50.0)))


def e50ii_volume_raw_to_db(raw: int) -> float:
    v = max(0, min(149, int(raw)))
    if v == 0:
        return 0.0
    if v <= 100:
        return -(v / 2.0)
    return -float(v - 50)


# D900: -99.0 .. +8.0 dB -> 0 .. 214 (raw = round(2*dB + 198))
def d900_volume_db_to_raw(db: float) -> int:
    clamped = max(-99.0, min(8.0, float(db)))
    return max(0, min(214, _js_round(2.0 * clamped + 198.0)))


def d900_volume_raw_to_db(raw: int) -> float:
    v = max(0, min(214, int(raw)))
    return (v - 198) * 0.5


def gen2_volume_db_to_raw(family: str, db: float, volume_step: str = "half_db") -> int:
    if family == "e50ii":
        return e50ii_volume_db_to_raw(db)
    if family == "d900":
        return d900_volume_db_to_raw(db)
    return dx5ii_volume_db_to_raw(db, volume_step)


def gen2_volume_raw_to_db(family: str, raw: int, volume_step: str = "half_db") -> float:
    if family == "e50ii":
        return e50ii_volume_raw_to_db(raw)
    if family == "d900":
        return d900_volume_raw_to_db(raw)
    return dx5ii_volume_raw_to_db(raw, volume_step)


def decode_gen2_balance_steps(raw: int) -> int:
    """将 Gen2 有符号 0.1 dB 平衡值（-95..+95，步长 5）转为 UI 步数 (-19..+19)。"""
    signed = _s32(raw)
    clamped = max(-95, min(95, 5 * _js_round(signed / 5.0)))
    return clamped // 5


def encode_gen2_balance_steps(steps: int) -> int:
    """将 UI 平衡步数 (-19..+19) 编码为 Gen2 有符号 0.1 dB 整数 (-95..+95 -> uint32)。"""
    clamped = max(-19, min(19, int(round(steps))))
    return (clamped * 5) & 0xFFFFFFFF


def decode_gen2_sampling(raw: int) -> Tuple[Optional[int], Optional[str]]:
    """解析 Gen2 采样率码（1..16 查表，>=8000 直接视为 Hz）。"""
    v = int(raw) & 0xFFFFFFFF
    if v == 0:
        return None, None
    if v < len(GEN2_SAMPLE_RATE_TABLE):
        hz = GEN2_SAMPLE_RATE_TABLE[v]
        return (hz, "DSD" if hz > 768000 else "PCM") if hz > 0 else (None, None)
    if v >= 8000:
        return v, ("DSD" if v > 768000 else "PCM")
    return None, None


# ---------------------------------------------------------------------------
# DX1 II 业务字段编解码
# ---------------------------------------------------------------------------

def is_valid_output_mask(output_mask: int, fixed_0db: bool = False) -> bool:
    if output_mask < 1 or output_mask > int(OutputBit.ALL):
        return False
    if fixed_0db and (output_mask & OutputBit.HP):
        return False
    return True


def has_analog_output(output_mask: int) -> bool:
    return bool(output_mask & (OutputBit.LO | OutputBit.HP))


def has_opt_output(output_mask: int) -> bool:
    return bool(output_mask & OutputBit.OPT)


def is_target_available(output_mask: int, target: str) -> bool:
    return has_analog_output(output_mask) if target == "analog" else has_opt_output(output_mask)


def encode_output_state_word(
    output_mask: int,
    fixed_0db: bool,
    volume_linked: bool,
    control_target: str,
    peq_route: str,
) -> int:
    if not is_valid_output_mask(output_mask, fixed_0db):
        raise ValueError(f"Invalid DX1 II output state: mask={output_mask}, fixed_0db={fixed_0db}")
    peq_code = PEQ_ROUTE_TO_CODE.get(peq_route)
    if peq_code is None:
        raise ValueError(f"Invalid PEQ route: {peq_route}")
    return (
        (output_mask & 7)
        | (8 if fixed_0db else 0)
        | (16 if volume_linked else 0)
        | (32 if control_target == "opt" else 0)
        | (peq_code << 6)
    )


def encode_mute_word(analog_muted: bool, opt_muted: bool) -> int:
    return (1 if analog_muted else 0) | (2 if opt_muted else 0)


def encode_balance(value: int) -> int:
    clamped = max(-19, min(19, int(round(value))))
    if clamped == 0:
        return 0
    if clamped < 0:
        return abs(clamped)
    return 19 + clamped


def decode_balance(raw: int) -> Optional[int]:
    if not isinstance(raw, int) or raw < 0 or raw > 38:
        return None
    if raw == 0:
        return 0
    if raw <= 19:
        return -raw
    return raw - 19


def encode_auto_screen_off(timeout: Union[int, str]) -> int:
    if timeout not in AUTO_SCREEN_OFF_VALUES:
        raise ValueError(f"Unsupported auto_screen_off value: {timeout}")
    return AUTO_SCREEN_OFF_VALUES.index(timeout)


def decode_auto_screen_off(raw: int) -> Optional[Union[int, str]]:
    if 0 <= raw < len(AUTO_SCREEN_OFF_VALUES):
        return AUTO_SCREEN_OFF_VALUES[raw]
    return None


def encode_auto_standby(timeout: Union[int, str]) -> int:
    if timeout not in AUTO_STANDBY_TO_RAW:
        raise ValueError(f"Unsupported auto_standby value: {timeout}")
    return AUTO_STANDBY_TO_RAW[timeout]


def decode_auto_standby(raw: int) -> Optional[Union[int, str]]:
    return RAW_TO_AUTO_STANDBY.get(raw)


def encode_knob_action(action: str, mask: int = 0) -> int:
    code = KNOB_ACTION_TO_CODE.get(action)
    if code is None:
        raise ValueError(f"Unsupported knob action: {action}")
    return ((code & 0xFFFF) << 16) | (mask & 0xFFFF)


def decode_knob_action(raw: int) -> Optional[Tuple[str, int]]:
    code = (raw >> 16) & 0xFFFF
    action = CODE_TO_KNOB_ACTION.get(code)
    if action is None:
        return None
    return action, raw & 0xFFFF


def decode_device_ui_state(raw: int) -> Optional[str]:
    if 0 <= raw < len(DEVICE_UI_STATES):
        return DEVICE_UI_STATES[raw]
    return None


def decode_bcd_version(raw: int) -> Optional[str]:
    if raw <= 0 or raw > 0xFFFFFFFF:
        return None
    hex_str = f"{raw:x}"
    if any(ch in "abcdef" for ch in hex_str):
        return None
    return f"{int(hex_str, 10) / 100.0:.2f}"


def decode_uac_versions(raw: int) -> Tuple[Optional[str], Optional[str]]:
    hi = (raw >> 16) & 0xFFFF
    lo = raw & 0xFFFF
    uac2 = decode_bcd_version(hi) if (hi & 0xF000) == 0x2000 else None
    uac1 = decode_bcd_version(lo) if (lo & 0xF000) == 0x1000 else None
    return uac1, uac2


def decode_web_feature_flag(frame: HidFrame) -> Optional[int]:
    if (
        frame.cmd != Cmd.WEB_FEATURE_FLAG
        or frame.total_frame_len != 1
        or frame.cur_frame != 1
        or frame.protocol_type not in VALID_MIC_VU_PROTOCOLS
    ):
        return None
    return frame.data & 0xFFFFFFFF


def feature_flag_to_mode(flag: Optional[int]) -> str:
    if flag == WEB_FEATURE_NEXT:
        return "next"
    if flag in (WEB_FEATURE_LEGACY, WEB_FEATURE_UNSUPPORTED):
        return "legacy"
    return "unknown"


def decode_sampling(raw: int) -> Tuple[Optional[int], Optional[str]]:
    if raw <= 0:
        return None, None
    fmt = "DSD" if raw > 768000 else "PCM"
    return raw, fmt


def format_sample_rate(sample_rate: Optional[int], sample_format: Optional[str]) -> str:
    if not sample_rate or sample_rate <= 0:
        return "未锁定"
    dsd_names = {
        2822400: "DSD64",
        5644800: "DSD128",
        11289600: "DSD256",
        22579200: "DSD512",
        45158400: "DSD1024",
    }
    if sample_format == "DSD" or sample_rate > 768000:
        if sample_rate in dsd_names:
            return dsd_names[sample_rate]
        return f"DSD {sample_rate / 1_000_000:.2f}MHz"
    if sample_rate >= 1000:
        khz = sample_rate / 1000.0
        khz_str = f"{int(khz)}" if khz.is_integer() else f"{khz:.1f}"
        return f"PCM {khz_str}kHz"
    return f"PCM {sample_rate}Hz"


def is_vu_capabilities_supported(data: int) -> bool:
    return (
        ((data >> 24) & 0xFF) == 2
        and ((data >> 16) & 0xFF) == 20
        and ((data >> 8) & 0xFF) == 3
        and (data & 63) == 63
    )


def sample_rate_to_vu_format(sample_rate: Optional[int], sample_format: Optional[str]) -> Optional[int]:
    if sample_format == "DSD":
        return 15
    if sample_format == "PCM" and sample_rate in VU_SAMPLE_RATES:
        idx = VU_SAMPLE_RATES.index(sample_rate)
        if idx > 0:
            return idx
    return None


def decode_eq_enable_state(raw: int) -> bool:
    if raw & 4:
        return bool(raw & 2)
    return bool(raw & 1)


# ---------------------------------------------------------------------------
# DX1 II 多帧编解码：0x810A (12 帧) 与 0x810D (7 帧)
# ---------------------------------------------------------------------------

def decode_output_state_words(words: Sequence[int]) -> Optional[OutputStateData]:
    if len(words) != 12:
        return None
    proto_word = words[OutputFrameIndex.PROTOCOL - 1]
    proto_ver = proto_word & 0xFF
    proto_cap = (proto_word >> 8) & 0xFF
    state_word = words[OutputFrameIndex.STATE - 1]
    output_mask = state_word & 7
    fixed_0db = bool((state_word >> 3) & 1)
    peq_code = (state_word >> 6) & 3

    if proto_ver != 2 or not is_valid_output_mask(output_mask, fixed_0db):
        return None
    if peq_code > 2 or (state_word & ~0xFF) != 0:
        return None

    vol_indices = (
        OutputFrameIndex.HP_VOLUME - 1,
        OutputFrameIndex.LO_VOLUME - 1,
        OutputFrameIndex.LO_HP_VOLUME - 1,
        OutputFrameIndex.OPT_VOLUME - 1,
        OutputFrameIndex.SNAPSHOT_HP_VOLUME - 1,
        OutputFrameIndex.SNAPSHOT_LO_VOLUME - 1,
        OutputFrameIndex.SNAPSHOT_LO_HP_VOLUME - 1,
        OutputFrameIndex.SNAPSHOT_OPT_VOLUME - 1,
    )
    if any(words[i] < 0 or words[i] > VOLUME_RAW_MAX for i in vol_indices):
        return None

    mute_word = words[OutputFrameIndex.MUTE - 1]
    snap_word = words[OutputFrameIndex.SNAPSHOT_STATE - 1]
    if (mute_word & ~3) != 0 or (snap_word & ~0xFF) != 0:
        return None

    volume_linked = bool((state_word >> 4) & 1)
    control_target = "opt" if ((state_word >> 5) & 1) else "analog"
    peq_route = CODE_TO_PEQ_ROUTE[peq_code]

    if not fixed_0db and not is_target_available(output_mask, control_target):
        return None
    if volume_linked and (fixed_0db or not has_analog_output(output_mask) or not has_opt_output(output_mask)):
        return None

    snap_valid = bool(snap_word & 1)
    snap_mask = (snap_word >> 1) & 7
    snap_linked = bool((snap_word >> 4) & 1)
    snap_target = "opt" if ((snap_word >> 5) & 1) else "analog"
    if snap_valid:
        if not is_valid_output_mask(snap_mask, False):
            return None
        if not is_target_available(snap_mask, snap_target):
            return None
        if snap_linked and (not has_analog_output(snap_mask) or not has_opt_output(snap_mask)):
            return None

    snapshot = OutputSnapshotRestore(
        valid=snap_valid,
        output_mask=snap_mask,
        volume_linked=snap_linked,
        control_target=snap_target,
        analog_muted=bool((snap_word >> 6) & 1),
        opt_muted=bool((snap_word >> 7) & 1),
        hp_volume=words[OutputFrameIndex.SNAPSHOT_HP_VOLUME - 1],
        lo_volume=words[OutputFrameIndex.SNAPSHOT_LO_VOLUME - 1],
        lo_hp_volume=words[OutputFrameIndex.SNAPSHOT_LO_HP_VOLUME - 1],
        opt_volume=words[OutputFrameIndex.SNAPSHOT_OPT_VOLUME - 1],
    )

    return OutputStateData(
        protocol_version=proto_ver,
        capabilities=proto_cap,
        output_mask=output_mask,
        fixed_0db=fixed_0db,
        volume_linked=volume_linked,
        control_target=control_target,
        peq_route=peq_route,
        hp_volume=words[OutputFrameIndex.HP_VOLUME - 1],
        lo_volume=words[OutputFrameIndex.LO_VOLUME - 1],
        lo_hp_volume=words[OutputFrameIndex.LO_HP_VOLUME - 1],
        opt_volume=words[OutputFrameIndex.OPT_VOLUME - 1],
        analog_muted=bool(mute_word & 1),
        opt_muted=bool(mute_word & 2),
        fixed_restore_snapshot=snapshot,
    )


def decode_output_incremental(frame: HidFrame) -> Optional[dict[str, Any]]:
    if frame.cmd != Cmd.OUTPUT_STATE or frame.total_frame_len != 12:
        return None
    if OutputFrameIndex.HP_VOLUME <= frame.cur_frame <= OutputFrameIndex.OPT_VOLUME:
        if frame.data < 0 or frame.data > VOLUME_RAW_MAX:
            return None
        field_map = {
            OutputFrameIndex.HP_VOLUME: "hp_volume",
            OutputFrameIndex.LO_VOLUME: "lo_volume",
            OutputFrameIndex.LO_HP_VOLUME: "lo_hp_volume",
            OutputFrameIndex.OPT_VOLUME: "opt_volume",
        }
        return {field_map[OutputFrameIndex(frame.cur_frame)]: frame.data}
    if frame.cur_frame == OutputFrameIndex.MUTE:
        if (frame.data & ~3) != 0:
            return None
        return {
            "analog_muted": bool(frame.data & 1),
            "opt_muted": bool(frame.data & 2),
        }
    return None


def decode_cycle_range_words(words: Sequence[int]) -> Optional[CycleRangeData]:
    if len(words) != 7:
        return None
    proto_word = words[CycleFrameIndex.PROTOCOL - 1]
    proto_ver = proto_word & 0xFF
    proto_cap = (proto_word >> 8) & 0xFF
    if proto_ver != 1:
        return None

    parsed = {
        "output": words[CycleFrameIndex.OUTPUT - 1],
        "fixed_output": words[CycleFrameIndex.FIXED_OUTPUT - 1],
        "peq_route": words[CycleFrameIndex.PEQ_ROUTE - 1],
        "filter": words[CycleFrameIndex.FILTER - 1],
        "eq": words[CycleFrameIndex.EQ - 1],
        "scene": words[CycleFrameIndex.SCENE - 1],
    }
    for key, max_mask in CYCLE_MAX_MASKS.items():
        val = parsed[key]
        if val < 1 or (val & ~max_mask) != 0:
            return None

    return CycleRangeData(
        protocol_version=proto_ver,
        capabilities=proto_cap,
        **parsed,
    )


def build_output_write_report(field: str, value: int) -> bytes:
    index_map = {
        "state": OutputFrameIndex.STATE,
        "hp_volume": OutputFrameIndex.HP_VOLUME,
        "lo_volume": OutputFrameIndex.LO_VOLUME,
        "lo_hp_volume": OutputFrameIndex.LO_HP_VOLUME,
        "opt_volume": OutputFrameIndex.OPT_VOLUME,
        "mute": OutputFrameIndex.MUTE,
    }
    if field not in index_map:
        raise ValueError(f"Unsupported outputState write field: {field}")
    if field == "state":
        data = value & 0xFFFFFFFF
    elif field == "mute":
        data = value & 3
    else:
        data = max(VOLUME_RAW_MIN, min(VOLUME_RAW_MAX, int(round(value))))
    return encode_hid_report(
        cmd=Cmd.OUTPUT_STATE,
        data=data,
        protocol_type=ProtocolType.WRITE_NACK,
        total_frame_len=12,
        cur_frame=int(index_map[field]),
        include_crc=False,
    )


def build_cycle_write_report(group: str, mask: int) -> bytes:
    canon = CYCLE_GROUP_ALIASES.get(group)
    if canon is None:
        raise ValueError(f"Unsupported cycle range group: {group}")
    max_mask = CYCLE_MAX_MASKS[canon]
    val = int(mask) & 0xFFFFFFFF
    if val < 1 or (val & ~max_mask) != 0:
        raise ValueError(f"Cycle range mask for '{canon}' must keep at least one valid item (got {mask})")
    return encode_hid_report(
        cmd=Cmd.CYCLE_RANGE,
        data=val,
        protocol_type=ProtocolType.WRITE_NACK,
        total_frame_len=7,
        cur_frame=int(CYCLE_GROUP_FRAME_MAP[canon]),
        include_crc=False,
    )


# ---------------------------------------------------------------------------
# Gen2 多帧设置快照解码器（DX5 II / E50 II / DX9 Discrete / D900）
# ---------------------------------------------------------------------------

def _pick(seq: Sequence[str], idx: int, default: str) -> str:
    return seq[idx] if 0 <= idx < len(seq) else default


def _decode_embedded_name(words: Sequence[int], start: int = 1, count: int = 8) -> Optional[str]:
    buf = bytearray()
    for i in range(count):
        if start + i >= len(words):
            break
        w = words[start + i] & 0xFFFFFFFF
        for b in (w & 0xFF, (w >> 8) & 0xFF, (w >> 16) & 0xFF, (w >> 24) & 0xFF):
            if b == 0:
                return buf.decode("utf-8", errors="replace").strip() or None
            buf.append(b)
    return buf.decode("utf-8", errors="replace").strip() or None


def decode_dx5ii_settings_words(words: Sequence[int]) -> Optional[Gen2SettingsSnapshot]:
    """解析 DX5 II 0x710C 多帧设置快照（45 帧标准版或 52 帧 v2.40+ 版）。"""
    if len(words) < 45:
        return None
    vol_step = "one_db" if (words[32] & 1) else "half_db"
    vol_db = dx5ii_volume_raw_to_db(words[9], vol_step)
    sr, fmt = decode_gen2_sampling(words[27])
    conv_mask = words[43]
    conv = "c2" if conv_mask == 2 else "c1"
    simple_map = {1: "s1", 2: "s2", 4: "s3", 8: "s4"}
    simple = simple_map.get(words[44], "s1")

    screen_off: Union[int, str] = "off"
    knob_double = "output_select"
    if len(words) >= 52:
        raw_to = words[48]
        screen_off = raw_to if raw_to in (10, 30, 60) else "off"
        knob_double = _pick(DX5II_KNOB_CODES, words[51], "output_select")

    return Gen2SettingsSnapshot(
        family="dx5ii",
        powered=(words[0] == 1),
        volume_db=vol_db,
        muted=(words[10] == 1),
        input_source=_pick(DX5II_INPUT_CODES, words[11], "usb"),
        output_mode_id=_pick(DX5II_OUTPUT_CODES, words[12], "all"),
        high_gain=(words[13] == 1),
        home_page=_pick(HOME_PAGE_CODES, words[14], "normal"),
        power_trigger=_pick(POWER_TRIGGER_CODES, words[16], "signal"),
        balance_steps=decode_gen2_balance_steps(words[17]),
        pcm_filter=max(0, min(7, int(words[18]))),
        line_mode="dac" if words[19] == 1 else "preamp",
        bluetooth_mode=_pick(DX5II_BT_MODE_CODES, words[20], "always"),
        remote_enabled=(words[22] == 1),
        knob_single_action=_pick(DX5II_KNOB_CODES, words[23], "input_select"),
        knob_double_action=knob_double,
        uac_mode="uac2" if words[24] == 1 else "uac1",
        brightness=max(1, min(3, int(words[25]) + 1)),
        sample_rate=sr,
        sample_format=fmt,
        opt_input_mode=1 if words[29] == 1 else 0,
        volume_step=vol_step,
        polarity="reverse" if words[33] == 1 else "normal",
        crossfeed_type=_pick(CROSSFEED_TYPE_CODES, words[42], "off"),
        crossfeed_conv=conv,
        crossfeed_simple=simple,
        auto_screen_off=screen_off,
        device_name=_decode_embedded_name(words, 1, 8),
    )


def decode_e50ii_settings_words(words: Sequence[int]) -> Optional[Gen2SettingsSnapshot]:
    """解析 E50 II 0x710C 49 帧设置快照（偏移为字节 / 4）。"""
    if len(words) < 49:
        return None
    sr, fmt = decode_gen2_sampling(words[27])
    raw_dim = words[35]
    dim_val: Union[int, str] = raw_dim if raw_dim in (5, 10, 30, 60) else "off"
    raw_stby = words[26]
    stby_val: Union[int, str] = raw_stby if raw_stby in (1, 5, 10) else "off"

    return Gen2SettingsSnapshot(
        family="e50ii",
        powered=(words[0] != 0),
        volume_db=e50ii_volume_raw_to_db(words[9]),
        muted=(words[10] != 0),
        input_source=_pick(DX5II_INPUT_CODES, words[11], "usb"),
        output_mode_id=_pick(E50II_OUTPUT_CODES, words[12], "both"),
        peq_enabled=(words[13] != 0),
        peq_slot=max(0, min(2, int(words[14]))),
        bluetooth_mode=_pick(E50II_BT_MODE_CODES, words[15], "always"),
        remote_enabled=(words[18] != 0),
        uac_mode="uac2" if words[19] == 0 else "uac1",
        brightness=max(1, min(3, int(words[20]) + 1)),
        pcm_filter=max(0, min(5, int(words[23]))),
        line_mode="dac" if words[25] != 0 else "preamp",
        auto_standby=stby_val,
        sample_rate=sr,
        sample_format=fmt,
        output_level="5V" if words[29] != 0 else "4V",
        balance_steps=decode_gen2_balance_steps(words[33]),
        polarity="reverse" if words[34] != 0 else "normal",
        auto_screen_off=dim_val,
        display_mode="sampleRate" if words[36] != 0 else "volume",
        device_name=_decode_embedded_name(words, 1, 8),
    )


def decode_dx9d_settings_words(words: Sequence[int]) -> Optional[Gen2SettingsSnapshot]:
    """解析 DX9 Discrete 0x710C 56 帧设置快照。"""
    if len(words) < 56:
        return None
    vol_step = "one_db" if (words[32] != 0) else "half_db"
    vol_db = dx5ii_volume_raw_to_db(words[9], vol_step)
    sr, fmt = decode_gen2_sampling(words[27])
    return Gen2SettingsSnapshot(
        family="dx9d",
        powered=(words[0] != 0),
        volume_db=vol_db,
        muted=(words[10] != 0),
        input_source=_pick(FLAGSHIP_INPUT_CODES, words[11], "usb"),
        output_mode_id=_pick(DX9D_OUTPUT_CODES, words[12], "all"),
        high_gain=(words[13] != 0),
        home_page=_pick(HOME_PAGE_CODES, words[14], "normal"),
        power_trigger=_pick(POWER_TRIGGER_CODES, words[16], "signal"),
        balance_steps=decode_gen2_balance_steps(words[17]),
        line_mode="dac" if words[19] != 0 else "preamp",
        bluetooth_mode="always" if words[20] != 0 else "off",
        remote_enabled=(words[22] != 0),
        uac_mode="uac2" if words[24] != 0 else "uac1",
        brightness=max(1, min(4, int(words[25]) + 1)),
        sample_rate=sr,
        sample_format=fmt,
        volume_step=vol_step,
        polarity="reverse" if words[33] != 0 else "normal",
        crossfeed_type=_pick(CROSSFEED_TYPE_CODES, words[42], "off"),
        crossfeed_conv=_pick(CROSSFEED_CONV_CODES, words[43], "c1"),
        crossfeed_simple=_pick(CROSSFEED_SIMPLE_CODES, words[44], "s1"),
        uac2_version=decode_bcd_version(words[45]),
        software_version=decode_bcd_version(words[46]),
        peq_enabled=(words[54] != 0),
        peq_slot=max(0, min(9, int(words[55]))),
        device_name=_decode_embedded_name(words, 1, 8),
    )


def decode_d900_settings_words(words: Sequence[int]) -> Optional[Gen2SettingsSnapshot]:
    """解析 D900 0x710C 51 帧设置快照。"""
    if len(words) < 51:
        return None
    sr, fmt = decode_gen2_sampling(words[26])
    return Gen2SettingsSnapshot(
        family="d900",
        powered=(words[0] != 0),
        volume_db=d900_volume_raw_to_db(words[9]),
        muted=(words[10] != 0),
        input_source=_pick(FLAGSHIP_INPUT_CODES, words[11], "usb"),
        output_mode_id=_pick(D900_OUTPUT_CODES, words[12], "all"),
        output_level="5V" if words[13] != 0 else "4V",
        home_page=_pick(HOME_PAGE_CODES, words[14], "normal"),
        power_trigger=_pick(POWER_TRIGGER_CODES, words[16], "signal"),
        balance_steps=decode_gen2_balance_steps(words[17]),
        uac_mode="uac2" if words[19] != 0 else "uac1",
        bluetooth_mode="always" if words[20] != 0 else "off",
        remote_enabled=(words[22] != 0),
        brightness=max(1, min(4, int(words[24]) + 1)),
        sample_rate=sr,
        sample_format=fmt,
        volume_step="one_db" if words[30] != 0 else "half_db",
        polarity="reverse" if words[31] != 0 else "normal",
        crossfeed_type=_pick(CROSSFEED_TYPE_CODES, words[43], "off"),
        crossfeed_conv=_pick(CROSSFEED_CONV_CODES, words[44], "c1"),
        crossfeed_simple=_pick(CROSSFEED_SIMPLE_CODES, words[45], "s1"),
        peq_enabled=(words[47] != 0),
        peq_slot=max(0, min(9, int(words[48]))),
        software_version=decode_bcd_version(words[49]),
        uac2_version=decode_bcd_version(words[50]),
        device_name=_decode_embedded_name(words, 1, 8),
    )


# ---------------------------------------------------------------------------
# 多帧拼包器：DX1 II (Output/Cycle/Mic/PEQ) + Gen2 (Settings/VU)
# ---------------------------------------------------------------------------

class OutputStateAssembler:
    def __init__(self) -> None:
        self._frames: Optional[list[Optional[int]]] = None

    def reset(self) -> None:
        self._frames = None

    def ingest(self, frame: HidFrame) -> Tuple[Optional[OutputStateData], Optional[dict[str, Any]]]:
        if frame.cmd != Cmd.OUTPUT_STATE or frame.total_frame_len != 12:
            return None, None
        if frame.cur_frame < 1 or frame.cur_frame > 12:
            return None, None
        if self._frames is None and frame.cur_frame != 1:
            return None, decode_output_incremental(frame)
        if self._frames is None or frame.cur_frame == 1:
            self._frames = [None] * 12
        self._frames[frame.cur_frame - 1] = frame.data
        if any(w is None for w in self._frames):
            return None, None
        words = [int(w) for w in self._frames if w is not None]
        self._frames = None
        return decode_output_state_words(words), None


class CycleRangeAssembler:
    def __init__(self) -> None:
        self._frames: Optional[list[Optional[int]]] = None

    def reset(self) -> None:
        self._frames = None

    def ingest(self, frame: HidFrame) -> Optional[CycleRangeData]:
        if frame.cmd != Cmd.CYCLE_RANGE or frame.total_frame_len != 7:
            return None
        if frame.cur_frame < 1 or frame.cur_frame > 7:
            return None
        if self._frames is None and frame.cur_frame != 1:
            return None
        if self._frames is None or frame.cur_frame == 1:
            self._frames = [None] * 7
        self._frames[frame.cur_frame - 1] = frame.data
        if any(w is None for w in self._frames):
            return None
        words = [int(w) for w in self._frames if w is not None]
        self._frames = None
        return decode_cycle_range_words(words)


class MicStateAssembler:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._words: list[int] = []
        self._started_at: float = 0.0

    def reset(self) -> None:
        self._words.clear()
        self._started_at = 0.0

    def ingest(self, frame: HidFrame) -> Optional[MicStateData]:
        if frame.cmd != Cmd.MIC_STATE:
            return None
        if not frame.crc_valid or frame.protocol_type not in VALID_MIC_VU_PROTOCOLS:
            return None
        if frame.total_frame_len != 4:
            self.reset()
            return None

        now = self._clock()
        if frame.cur_frame == 1:
            self.reset()
            self._started_at = now
        if (now - self._started_at) >= 1.0 or frame.cur_frame != len(self._words) + 1:
            self.reset()
            return None

        self._words.append(frame.data)
        if len(self._words) < 4:
            return None

        w0, w1, w2, w3 = self._words
        self.reset()

        volume = w1 & 0xFF
        save_state = (w1 >> 16) & 3
        if volume > 100 or save_state > 2 or (w3 > 100 and w3 != 255):
            return None

        return MicStateData(
            version=(w0 >> 16) & 0xFFFF,
            capabilities=w0 & 0xFFFF,
            volume=volume,
            muted=bool(w1 & 0x100),
            gain_ready=bool(w1 & 0x200),
            physical_available=bool(w1 & 0x400),
            effective_gate=bool(w1 & 0x800),
            save_state=save_state,
            sequence=w2,
            saved_volume=None if w3 == 255 else w3,
            volume_clears_mute=bool(w0 & 32),
            opt_input_blocked=bool((w0 & 64) and (w1 & 4096)),
        )


class Gen2SettingsAssembler:
    """拼装 Gen2 (DX5 II / E50 II / DX9D / D900) 的 0x710C 多帧设置快照（自动兼容 0-based / 1-based）。"""

    def __init__(self) -> None:
        self._total: int = 0
        self._index_base: int = 0
        self._words: List[Optional[int]] = []

    def reset(self) -> None:
        self._total = 0
        self._index_base = 0
        self._words = []

    def ingest(self, frame: HidFrame, family: str) -> Optional[Gen2SettingsSnapshot]:
        if frame.cmd != CmdGen2.GET_SETTINGS or frame.total_frame_len < 45:
            return None
        total = frame.total_frame_len
        cur = frame.cur_frame

        if self._total != total or (cur == self._index_base and any(w is not None for w in self._words)):
            if cur == 0:
                base = 0
            elif cur == 1:
                base = 1
            else:
                base = 1 if family == "e50ii" else 0
            self._total = total
            self._index_base = base
            self._words = [None] * total

        idx = cur - self._index_base
        if idx < 0 or idx >= self._total:
            return None

        self._words[idx] = frame.data & 0xFFFFFFFF
        if any(w is None for w in self._words):
            return None

        words = [int(w) for w in self._words if w is not None]
        self.reset()
        if family == "dx5ii":
            return decode_dx5ii_settings_words(words)
        if family == "e50ii":
            return decode_e50ii_settings_words(words)
        if family == "dx9d":
            return decode_dx9d_settings_words(words)
        if family == "d900":
            return decode_d900_settings_words(words)
        return None


class Gen2VuAssembler:
    """拼装 Gen2 (DX5 II / DX9D / D900: 0x7130; E50 II: 0x7137) 2 帧实时左右声道 VU 电平。"""

    def __init__(self) -> None:
        self._bytes: List[Optional[int]] = []
        self._total: int = 0
        self._base: int = 0

    def reset(self) -> None:
        self._bytes = []
        self._total = 0
        self._base = 0

    def ingest(self, frame: HidFrame) -> Optional[Tuple[float, float, float, float]]:
        """返回 (left_height, right_height, left_db, right_db) 或 None。"""
        if frame.cmd not in (CmdGen2.VU_DATA, CmdGen2.E50II_VU):
            return None
        w = frame.data & 0xFFFFFFFF
        chunk = [w & 0xFF, (w >> 8) & 0xFF, (w >> 16) & 0xFF, (w >> 24) & 0xFF]

        total = max(1, frame.total_frame_len)
        if total == 1:
            self.reset()
            l_pct = max(0, min(100, _s16(chunk[0], chunk[1])))
            r_pct = max(0, min(100, _s16(chunk[2], chunk[3])))
            l_h = l_pct / 100.0
            r_h = r_pct / 100.0
            return l_h, r_h, -60.0 + 60.0 * l_h, -60.0 + 60.0 * r_h

        cur = frame.cur_frame
        if self._total != total or (cur == self._base and any(b is not None for b in self._bytes)):
            base = 0 if cur == 0 else (1 if cur == 1 else self._base)
            self._total = total
            self._base = base
            self._bytes = [None] * (4 * total)

        idx = cur - self._base
        if idx < 0 or idx >= self._total:
            self.reset()
            return None
        for i, b in enumerate(chunk):
            self._bytes[4 * idx + i] = b

        if len(self._bytes) >= 8 and all(b is not None for b in self._bytes[:8]):
            b = [int(x) for x in self._bytes[:8] if x is not None]
            self.reset()
            l_db = float(_s16(b[0], b[1]))
            r_db = float(_s16(b[2], b[3]))
            l_db = max(-60.0, min(0.0, l_db))
            r_db = max(-60.0, min(0.0, r_db))
            return vu_db_to_height(l_db), vu_db_to_height(r_db), l_db, r_db
        return None


def decode_peq_config_words(words: Sequence[int]) -> Optional[PeqConfigInfo]:
    if len(words) < 74:
        return None
    raw_bytes = bytearray()
    for i in range(4):
        w = words[i] & 0xFFFFFFFF
        raw_bytes.extend((w & 0xFF, (w >> 8) & 0xFF, (w >> 16) & 0xFF, (w >> 24) & 0xFF))
    filter_num = raw_bytes[15] or 11
    name_bytes = bytearray()
    for b in raw_bytes[:15]:
        if b == 0:
            break
        name_bytes.append(b)
    name = name_bytes.decode("utf-8", errors="replace").strip() or "Config"
    enabled_l = (words[4] & 0xFF) == 1
    enabled_r = (words[6] & 0xFF) == 1
    return PeqConfigInfo(
        name=name,
        filter_num=filter_num,
        enabled_l=enabled_l,
        enabled_r=enabled_r,
    )


class PeqUploadAssembler:
    """拼装 0x1106 机内 PEQ 配置上传流（兼容 3 组 / 5 组 / 10 组配置）。"""

    def __init__(self) -> None:
        self._buffer: dict[int, int] = {}
        self._expected_count: Optional[int] = None
        self._metadata: Optional[int] = None
        self._collected_configs: int = 0
        self._config_frame_len: Optional[int] = None
        self._emitted: bool = False

    def reset(self) -> None:
        self._buffer.clear()
        self._expected_count = None
        self._metadata = None
        self._collected_configs = 0
        self._config_frame_len = None
        self._emitted = False

    def ingest(self, frame: HidFrame) -> Optional[list[PeqConfigInfo]]:
        if frame.cmd != Cmd.UPLOAD:
            return None
        total = frame.total_frame_len
        cur = frame.cur_frame

        if total == 2:
            if cur == 0:
                if self._emitted or self._collected_configs > 0 or self._buffer:
                    self.reset()
                self._expected_count = frame.data & 0xFFFFFFFF
            elif cur == 1:
                self._metadata = frame.data & 0xFFFFFFFF
            return None

        if total >= 70 and 0 <= cur < total:
            if self._emitted and cur == 0:
                self.reset()
            if self._config_frame_len is None:
                self._config_frame_len = total
            stride = self._config_frame_len
            self._buffer[self._collected_configs * stride + cur] = frame.data & 0xFFFFFFFF
            if cur == total - 1:
                self._collected_configs += 1
                expected = self._expected_count if self._expected_count is not None else 3
                if self._collected_configs >= expected:
                    configs = self._parse_configs()
                    if configs:
                        self._emitted = True
                        return configs
        return None

    def _parse_configs(self) -> list[PeqConfigInfo]:
        if not self._buffer:
            return []
        stride = self._config_frame_len or 78
        count = max(self._collected_configs, self._expected_count or 0)
        if count <= 0:
            max_idx = max(self._buffer.keys())
            count = (max_idx + 1) // stride
        results: list[PeqConfigInfo] = []
        for idx in range(count):
            base = idx * stride
            chunk = [self._buffer.get(base + offset, 0) for offset in range(stride)]
            parsed = decode_peq_config_words(chunk)
            if parsed is not None:
                results.append(parsed)
        return results
