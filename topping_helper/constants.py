"""Topping-Helper 多机型官方中文常量词典、设备能力配置与提示文案。

覆盖所有共享 16 字节 Shifted-Frame USB HID 协议（VID=0x152A, PID=0x8750）的拓品桌面机型：
- TOPPING DX1 II (Next v2 / Legacy)
- TOPPING DX5 II / DX5 II 2000
- TOPPING E50 II
- TOPPING DX9 Discrete
- TOPPING D900

不依赖 PySide6 或任何第三方库，供主窗口、Extra 扩展窗、协议层、模拟器与测试复用。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Tuple


# ---------------------------------------------------------------------------
# 基础数据结构
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OptionItem:
    """通用枚举选项定义。"""

    value: Any
    label: str
    short_label: str = ""
    tooltip: str = ""
    en_label: str = ""

    @property
    def display_short(self) -> str:
        return self.short_label or self.label


@dataclass(frozen=True)
class PcmFilterItem:
    """PCM 数字滤波器条目 (F-1 ~ F-8)。"""

    value: int
    code: str
    name_zh: str
    name_en: str
    description: str

    @property
    def label(self) -> str:
        return f"{self.code} {self.name_zh}"

    @property
    def full_label(self) -> str:
        return f"{self.code} {self.name_zh} ({self.name_en})"


@dataclass(frozen=True)
class CycleBitItem:
    """循环切换范围的单个位掩码选项。"""

    bit: int
    label: str
    short_label: str = ""
    tooltip: str = ""
    value: Any = None

    @property
    def display_short(self) -> str:
        return self.short_label or self.label


@dataclass(frozen=True)
class CycleGroupSpec:
    """循环切换范围的一组完整定义。"""

    key: str
    state_field: str
    title: str
    subtitle: str
    full_mask: int
    items: tuple[CycleBitItem, ...]
    columns: int = 3


@dataclass(frozen=True)
class DeviceProfile:
    """单款拓品设备的能力描述符，用于驱动动态 UI 与协议适配。"""

    family: str
    model_name: str
    short_name: str
    output_mode: str                  # "bitmask" (DX1 II) | "enum" (DX5 II / E50 II / DX9D / D900)
    input_options: Tuple[OptionItem, ...]
    output_options: Tuple[OptionItem, ...]
    gain_kind: str                    # "hp_gain" | "output_level" | "none"
    supports_fixed_0db: bool
    supports_mic: bool
    supports_vu: bool
    vu_channels: int                  # 3 (L/R/M) or 2 (L/R)
    supports_crossfeed: bool
    pcm_filter_count: int             # 8 / 6 / 0
    supports_opt_balance: bool
    supports_opt_input_mode: bool
    supports_cycle_ranges: bool
    supports_peq_route: bool
    supports_polarity: bool
    supports_volume_step: bool
    supports_power_trigger: bool
    supports_home_page: bool
    supports_bluetooth_mode: bool
    supports_uac_mode: bool
    scene_count: int                  # 3 (DX1 II) | 2 (Gen2)
    peq_slot_count: int               # 3 (DX1 II, E50 II) | 10 (DX5 II, DX9D, D900)
    volume_min_db: float = -99.0
    volume_max_db: float = 0.0
    brightness_options: Tuple[OptionItem, ...] = ()
    auto_screen_off_options: Tuple[OptionItem, ...] = ()
    auto_standby_options: Tuple[OptionItem, ...] = ()
    knob_options: Tuple[OptionItem, ...] = ()
    supports_knob_double: bool = True
    supports_knob_test: bool = False
    supports_resident_display: bool = False
    supports_remote_arrow: bool = False
    supports_remote_mute: bool = False
    supports_peq_factory_reset: bool = False


# ---------------------------------------------------------------------------
# 通用硬件常量
# ---------------------------------------------------------------------------

DEVICE_MODEL_NAME = "TOPPING Helper"
DEVICE_SHORT_NAME = "Topping"
USB_VID = 0x152A
USB_PID = 0x8750

# DX1 II 输出路由掩码位
OUTPUT_BIT_LO = 1
OUTPUT_BIT_HP = 2
OUTPUT_BIT_OPT = 4
OUTPUT_MASK_ALL = OUTPUT_BIT_LO | OUTPUT_BIT_HP | OUTPUT_BIT_OPT

# 声道平衡范围：每步 0.5 dB，-19 (-9.5 dB 偏左) ~ 0 (居中) ~ +19 (+9.5 dB 偏右)
BALANCE_MIN = -19
BALANCE_MAX = 19
BALANCE_STEP_DB = 0.5


# ---------------------------------------------------------------------------
# 各机型输入源、输出路由、增益与音频选项枚举
# ---------------------------------------------------------------------------

# DX1 II 输入源
INPUT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("usb", "USB 输入", short_label="USB", tooltip="USB 音频输入", en_label="USB"),
    OptionItem("opt", "OPT 光纤", short_label="OPT", tooltip="光纤数字输入 (Optical)", en_label="OPT"),
)
INPUT_LABELS: dict[str, str] = {item.value: item.label for item in INPUT_OPTIONS}

# DX5 II / E50 II 4 路输入源
GEN2_4_INPUT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("usb", "USB 输入", short_label="USB", tooltip="USB 音频输入", en_label="USB"),
    OptionItem("opt", "OPT 光纤", short_label="OPT", tooltip="光纤数字输入 (Optical)", en_label="OPT"),
    OptionItem("coax", "COAX 同轴", short_label="COAX", tooltip="同轴数字输入 (Coaxial)", en_label="COAX"),
    OptionItem("bt", "BT 蓝牙", short_label="BT", tooltip="蓝牙无线音频输入 (LDAC / aptX)", en_label="BT"),
)

# DX9 Discrete / D900 8 路输入源
FLAGSHIP_8_INPUT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("usb", "USB", short_label="USB", tooltip="USB 音频输入", en_label="USB"),
    OptionItem("opt1", "OPT 1", short_label="OPT1", tooltip="光纤输入 1", en_label="OPT1"),
    OptionItem("opt2", "OPT 2", short_label="OPT2", tooltip="光纤输入 2", en_label="OPT2"),
    OptionItem("coax1", "COAX 1", short_label="COAX1", tooltip="同轴输入 1", en_label="COAX1"),
    OptionItem("coax2", "COAX 2", short_label="COAX2", tooltip="同轴输入 2", en_label="COAX2"),
    OptionItem("aes", "AES", short_label="AES", tooltip="AES/EBU 平衡数字输入", en_label="AES"),
    OptionItem("iis", "IIS", short_label="IIS", tooltip="IIS / I2S 数字输入", en_label="IIS"),
    OptionItem("bt", "蓝牙 BT", short_label="BT", tooltip="蓝牙音频输入", en_label="BT"),
)

# DX5 II 7 路输出路由（严格对齐官方 dx5iiOutputType 0..6）
DX5II_OUTPUT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("all", "全部输出", short_label="ALL", tooltip="同时启用全部耳机与线路输出", en_label="ALL"),
    OptionItem("hp_all", "全耳机", short_label="HP ALL", tooltip="同时启用 6.35mm 单端与 4.4mm/XLR 平衡耳机输出", en_label="HPA ALL"),
    OptionItem("line_all", "全线路", short_label="LO ALL", tooltip="同时启用 RCA 与 XLR 线路输出", en_label="LO ALL"),
    OptionItem("hp_single", "单端耳机", short_label="HP SE", tooltip="仅 6.35mm 单端耳机输出", en_label="HPA SE"),
    OptionItem("hp_balanced", "平衡耳机", short_label="HP BAL", tooltip="仅 4.4mm / 4-pin XLR 平衡耳机输出", en_label="HPA BAL"),
    OptionItem("line_single", "单端线路", short_label="LO RCA", tooltip="仅 RCA 单端线路输出", en_label="LO SE"),
    OptionItem("line_balanced", "平衡线路", short_label="LO XLR", tooltip="仅 XLR 平衡线路输出", en_label="LO BAL"),
)

# E50 II 3 路输出路由（严格对齐官方 e50iiOutputType 0..2）
E50II_OUTPUT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("rca", "RCA 单端", short_label="RCA", tooltip="仅 RCA 单端线路输出", en_label="RCA"),
    OptionItem("trs", "TRS 平衡", short_label="TRS", tooltip="仅 TRS 平衡线路输出", en_label="TRS"),
    OptionItem("both", "RCA + TRS", short_label="全部", tooltip="同时启用 RCA 与 TRS 线路输出", en_label="RCA + TRS"),
)

# DX9 Discrete 11 路输出路由（严格对齐官方 dx9d outputType 0..10）
DX9D_OUTPUT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("all", "全部输出", short_label="ALL", tooltip="全部输出通路", en_label="ALL"),
    OptionItem("hp_all", "全耳机", short_label="HP ALL", tooltip="全部耳机接口输出", en_label="HP ALL"),
    OptionItem("line_all", "全线路 (DAC)", short_label="LO ALL", tooltip="全部线路 DAC 输出", en_label="LO ALL"),
    OptionItem("pre_all", "全前级 (PRE)", short_label="PRE ALL", tooltip="全部前级输出", en_label="PRE ALL"),
    OptionItem("hp_635", "耳机 6.35mm", short_label="6.35", tooltip="6.35mm 单端耳机输出", en_label="HP 6.35"),
    OptionItem("hp_44", "耳机 4.4mm", short_label="4.4", tooltip="4.4mm 平衡耳机输出", en_label="HP 4.4"),
    OptionItem("hp_xlr4", "耳机 XLR4", short_label="XLR4", tooltip="4-Pin XLR 平衡耳机输出", en_label="HP XLR4"),
    OptionItem("line_rca", "线路 RCA", short_label="LO RCA", tooltip="RCA 线路输出", en_label="LO RCA"),
    OptionItem("line_xlr", "线路 XLR", short_label="LO XLR", tooltip="XLR 线路输出", en_label="LO XLR"),
    OptionItem("pre_rca", "前级 RCA", short_label="PRE RCA", tooltip="RCA 前级输出", en_label="PRE RCA"),
    OptionItem("pre_xlr", "前级 XLR", short_label="PRE XLR", tooltip="XLR 前级输出", en_label="PRE XLR"),
)

# D900 3 路输出模式（严格对齐官方 d900 outputType 0..2）
D900_OUTPUT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("dac", "纯解码 DAC", short_label="DAC", tooltip="固定满幅纯解码输出（不调节音量）", en_label="DAC"),
    OptionItem("pre", "前级 PRE", short_label="PRE", tooltip="可调音量前级输出（-99.0 ~ +8.0 dB）", en_label="PRE"),
    OptionItem("all", "DAC + PRE", short_label="ALL", tooltip="同时启用 DAC 与前级输出", en_label="ALL"),
)

GAIN_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(False, "低增益 (L)", short_label="低增益", tooltip="耳机低增益输出，适合高灵敏度耳塞/耳机", en_label="Low Gain"),
    OptionItem(True, "高增益 (H)", short_label="高增益", tooltip="耳机高增益输出，适合高阻抗或低灵敏度头戴耳机", en_label="High Gain"),
)
GAIN_LABELS: dict[bool, str] = {item.value: item.label for item in GAIN_OPTIONS}

OUTPUT_LEVEL_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("4V", "标准电平 (4V)", short_label="4V", tooltip="标准线路输出电平 (RCA 2V / 平衡 4V)", en_label="4V"),
    OptionItem("5V", "高电平 (5V)", short_label="5V", tooltip="高线路输出电平 (RCA 2.5V / 平衡 5V)", en_label="5V"),
)

PEQ_ROUTE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("analog", "模拟（LO / HP）", short_label="模拟", tooltip="PEQ 仅作用于模拟线路与耳机输出", en_label="Analog (LO / HP)"),
    OptionItem("opt", "数字（OPT）", short_label="光纤", tooltip="PEQ 仅作用于光纤数字输出", en_label="Digital (OPT)"),
    OptionItem("both", "模拟 + 数字", short_label="全部", tooltip="PEQ 同时作用于模拟（LO / HP）与光纤（OPT）输出", en_label="Analog + digital"),
)
PEQ_ROUTE_LABELS: dict[str, str] = {item.value: item.label for item in PEQ_ROUTE_OPTIONS}

CROSSFEED_TYPE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("off", "关闭", short_label="关闭", tooltip="关闭耳机交叉馈送 (Crossfeed)", en_label="Off"),
    OptionItem("convolution", "卷积声场", short_label="卷积", tooltip="卷积房间声学交叉馈送 (Small Room / Studio)", en_label="Convolution"),
    OptionItem("simple", "经典 BS2B", short_label="经典", tooltip="经典双耳声场模拟交叉馈送 (BS2B)", en_label="Simple"),
)

CROSSFEED_CONV_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("c1", "C1 小房间", short_label="小房间", tooltip="Small Room 卷积预设", en_label="Small Room"),
    OptionItem("c2", "C2 录音室", short_label="录音室", tooltip="Studio 卷积预设", en_label="Studio"),
)

CROSSFEED_SIMPLE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("s1", "S1 增强", short_label="增强", tooltip="Improved 预设", en_label="Improved"),
    OptionItem("s2", "S2 默认", short_label="默认", tooltip="BS2B Default 预设", en_label="Default"),
    OptionItem("s3", "S3 ChuMoy", short_label="ChuMoy", tooltip="BS2B ChuMoy 预设", en_label="ChuMoy"),
    OptionItem("s4", "S4 JanMeier", short_label="JanMeier", tooltip="BS2B JanMeier 预设", en_label="JanMeier"),
)

EQ_SLOT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(0, "OFF", short_label="OFF", tooltip="关闭机内本地 PEQ 均衡器", en_label="OFF"),
    OptionItem(1, "EQ1", short_label="EQ1", tooltip="启用机内预设 1", en_label="EQ1"),
    OptionItem(2, "EQ2", short_label="EQ2", tooltip="启用机内预设 2", en_label="EQ2"),
    OptionItem(3, "EQ3", short_label="EQ3", tooltip="启用机内预设 3", en_label="EQ3"),
)
EQ_SLOT_LABELS: dict[int, str] = {item.value: item.label for item in EQ_SLOT_OPTIONS}

SCENE_SLOT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(0, "场景 C1", short_label="C1", tooltip="设备场景记忆槽 1", en_label="C1"),
    OptionItem(1, "场景 C2", short_label="C2", tooltip="设备场景记忆槽 2", en_label="C2"),
    OptionItem(2, "场景 C3", short_label="C3", tooltip="设备场景记忆槽 3", en_label="C3"),
)
SCENE_SLOT_LABELS: dict[int, str] = {item.value: item.label for item in SCENE_SLOT_OPTIONS}

# DX1 II 普通模式 7 种输出组合
OUTPUT_NORMAL_COMBINATIONS: tuple[OptionItem, ...] = (
    OptionItem(1, "LO", short_label="LO", tooltip="仅线路输出 (L--)", en_label="L--"),
    OptionItem(2, "HP", short_label="HP", tooltip="仅耳机输出 (-H-)", en_label="-H-"),
    OptionItem(4, "OPT", short_label="OPT", tooltip="仅光纤输出 (--P)", en_label="--P"),
    OptionItem(3, "LO + HP", short_label="LO+HP", tooltip="线路 + 耳机同时输出 (LH-)", en_label="LH-"),
    OptionItem(5, "LO + OPT", short_label="LO+OPT", tooltip="线路 + 光纤同时输出 (L-P)", en_label="L-P"),
    OptionItem(6, "HP + OPT", short_label="HP+OPT", tooltip="耳机 + 光纤同时输出 (-HP)", en_label="-HP"),
    OptionItem(7, "LO + HP + OPT", short_label="全部", tooltip="线路 + 耳机 + 光纤全部输出 (LHP)", en_label="LHP"),
)

OUTPUT_FIXED_COMBINATIONS: tuple[OptionItem, ...] = (
    OptionItem(1, "LO", short_label="LO", tooltip="固定 0 dB 仅线路输出 (L--)", en_label="L--"),
    OptionItem(4, "OPT", short_label="OPT", tooltip="固定 0 dB 仅光纤输出 (--P)", en_label="--P"),
    OptionItem(5, "LO + OPT", short_label="LO+OPT", tooltip="固定 0 dB 线路 + 光纤同时输出 (L-P)", en_label="L-P"),
)

OUTPUT_COMBINATION_LABELS: dict[int, str] = {
    item.value: item.label for item in OUTPUT_NORMAL_COMBINATIONS
}
OUTPUT_COMBINATION_CODES: dict[int, str] = {
    item.value: item.en_label for item in OUTPUT_NORMAL_COMBINATIONS
}


# ---------------------------------------------------------------------------
# 8 种 PCM 数字滤波器 (F-1 ~ F-8，索引 0 ~ 7)
# ---------------------------------------------------------------------------

PCM_FILTERS: tuple[PcmFilterItem, ...] = (
    PcmFilterItem(
        value=0,
        code="F-1",
        name_zh="最小相位",
        name_en="Minimum Phase",
        description="最小相位滤波，无前振铃，瞬态自然生动。",
    ),
    PcmFilterItem(
        value=1,
        code="F-2",
        name_zh="线性相位快速滚降变迹",
        name_en="Linear Phase Fast Roll-Off (Apodizing)",
        description="线性相位变迹快速滚降，兼顾高频延伸与前振铃抑制。",
    ),
    PcmFilterItem(
        value=2,
        code="F-3",
        name_zh="线性相位快速滚降",
        name_en="Linear Phase Fast Roll-Off",
        description="经典线性相位快速滚降，频响平直、带外衰减陡峭。",
    ),
    PcmFilterItem(
        value=3,
        code="F-4",
        name_zh="线性相位快速滚降低纹波",
        name_en="Linear Phase Fast Roll-Off (Low Ripple)",
        description="线性相位低通带纹波快速滚降，通带更平滑精准。",
    ),
    PcmFilterItem(
        value=4,
        code="F-5",
        name_zh="线性相位慢速滚降",
        name_en="Linear Phase Slow Roll-Off",
        description="线性相位慢速滚降，时域脉冲响应更紧凑宽松。",
    ),
    PcmFilterItem(
        value=5,
        code="F-6",
        name_zh="最小相位快速滚降",
        name_en="Minimum Phase Fast Roll-Off",
        description="最小相位快速滚降，高频衰减迅速且无前振铃。",
    ),
    PcmFilterItem(
        value=6,
        code="F-7",
        name_zh="最小相位慢速滚降",
        name_en="Minimum Phase Slow Roll-Off",
        description="最小相位慢速滚降，听感柔和顺滑、后振铃极短。",
    ),
    PcmFilterItem(
        value=7,
        code="F-8",
        name_zh="最小相位慢速滚降低扩散",
        name_en="Minimum Phase Slow Roll-Off (Low Dispersion)",
        description="最小相位低色散慢速滚降，群延迟波动小，声场自然。",
    ),
)

PCM_FILTER_BY_VALUE: dict[int, PcmFilterItem] = {f.value: f for f in PCM_FILTERS}
PCM_FILTER_LABELS: dict[int, str] = {f.value: f.label for f in PCM_FILTERS}
PCM_FILTER_EN_LABELS: dict[int, str] = {f.value: f"{f.code} {f.name_en}" for f in PCM_FILTERS}


# ---------------------------------------------------------------------------
# 光纤、相位、音量步进、显示、电源与连接选项
# ---------------------------------------------------------------------------

OPT_INPUT_MODE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(
        0,
        "模式 1 (默认)",
        short_label="模式 1",
        tooltip="模式 1（标准模式）：适用于电脑声卡、播放器等标准数字信号源",
        en_label="Mode 1",
    ),
    OptionItem(
        1,
        "模式 2 (兼容增强)",
        short_label="模式 2",
        tooltip="模式 2（兼容模式）：当电视、游戏机或机顶盒光纤/同轴输入出现断音失锁时开启",
        en_label="Mode 2",
    ),
)
OPT_INPUT_MODE_LABELS: dict[int, str] = {item.value: item.label for item in OPT_INPUT_MODE_OPTIONS}

POLARITY_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("normal", "标准相位", short_label="标准", tooltip="正常绝对相位输出", en_label="Normal"),
    OptionItem("reverse", "反相输出", short_label="反相", tooltip="反转左右声道输出相位 (180°)", en_label="Reverse"),
)

VOLUME_STEP_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("half_db", "0.5 dB 精细", short_label="0.5 dB", tooltip="音量调节步进 0.5 dB", en_label="0.5 dB"),
    OptionItem("one_db", "1.0 dB 快速", short_label="1.0 dB", tooltip="音量调节步进 1.0 dB", en_label="1.0 dB"),
)

BRIGHTNESS_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(1, "低", short_label="低", tooltip="屏幕亮度档位 1（低）", en_label="Low (1)"),
    OptionItem(2, "中", short_label="中", tooltip="屏幕亮度档位 2（中）", en_label="Medium (2)"),
    OptionItem(3, "高", short_label="高", tooltip="屏幕亮度档位 3（高）", en_label="High (3)"),
)
BRIGHTNESS_LABELS: dict[int, str] = {item.value: item.label for item in BRIGHTNESS_OPTIONS}

BRIGHTNESS_WITH_AUTO_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(1, "低", short_label="低", tooltip="屏幕低亮度", en_label="Low"),
    OptionItem(2, "中", short_label="中", tooltip="屏幕中亮度", en_label="Medium"),
    OptionItem(3, "高", short_label="高", tooltip="屏幕高亮度", en_label="High"),
    OptionItem(4, "自动", short_label="自动", tooltip="无操作自动降低亮度", en_label="Auto"),
)

AUTO_SCREEN_OFF_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(5, "5 秒", short_label="5秒", tooltip="无操作 5 秒后自动息屏", en_label="5 s"),
    OptionItem(10, "10 秒", short_label="10秒", tooltip="无操作 10 秒后自动息屏", en_label="10 s"),
    OptionItem(30, "30 秒", short_label="30秒", tooltip="无操作 30 秒后自动息屏", en_label="30 s"),
    OptionItem(60, "60 秒", short_label="60秒", tooltip="无操作 60 秒后自动息屏", en_label="60 s"),
    OptionItem("off", "永不", short_label="永不", tooltip="屏幕常亮，不自动息屏", en_label="Never"),
)
AUTO_SCREEN_OFF_LABELS: dict[Any, str] = {item.value: item.label for item in AUTO_SCREEN_OFF_OPTIONS}

DX5II_SCREEN_OFF_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(10, "10 秒", short_label="10秒", tooltip="无操作 10 秒后息屏/降亮", en_label="10 s"),
    OptionItem(30, "30 秒", short_label="30秒", tooltip="无操作 30 秒后息屏/降亮", en_label="30 s"),
    OptionItem(60, "60 秒", short_label="60秒", tooltip="无操作 60 秒后息屏/降亮", en_label="60 s"),
    OptionItem("off", "永不", short_label="永不", tooltip="关闭自动息屏", en_label="Off"),
)

DISPLAY_MODE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("volume", "音量（d-U）", short_label="音量", tooltip="机身屏幕常驻显示当前输出音量 (d-U)", en_label="Volume (d-U)"),
    OptionItem("sampleRate", "采样率（d-S）", short_label="采样率", tooltip="机身屏幕常驻显示当前音频采样率 (d-S)", en_label="Sample rate (d-S)"),
)
DISPLAY_MODE_LABELS: dict[str, str] = {item.value: item.label for item in DISPLAY_MODE_OPTIONS}

HOME_PAGE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("normal", "常规信息", short_label="常规", tooltip="机身彩屏显示音量与采样率主界面", en_label="Normal"),
    OptionItem("vu", "VU 表头", short_label="VU 表", tooltip="机身彩屏显示指针/电平 VU 表", en_label="VU Meter"),
    OptionItem("fft", "FFT 频谱", short_label="FFT", tooltip="机身彩屏显示实时音频频谱", en_label="FFT"),
)

AUTO_STANDBY_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(1, "1 分钟", short_label="1分", tooltip="无有效信号 1 分钟后自动待机", en_label="1 min"),
    OptionItem(5, "5 分钟", short_label="5分", tooltip="无有效信号 5 分钟后自动待机", en_label="5 min"),
    OptionItem(10, "10 分钟", short_label="10分", tooltip="无有效信号 10 分钟后自动待机", en_label="10 min"),
    OptionItem("off", "永不", short_label="永不", tooltip="关闭自动待机，保持开机状态", en_label="Never"),
)
AUTO_STANDBY_LABELS: dict[Any, str] = {item.value: item.label for item in AUTO_STANDBY_OPTIONS}

POWER_TRIGGER_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("signal", "信号感应", short_label="信号", tooltip="检测到输入音频信号时自动开机，无信号自动待机", en_label="Signal"),
    OptionItem("trigger12v", "12V 触发", short_label="12V", tooltip="随 12V Trigger 接口联动开关机", en_label="12V Trigger"),
    OptionItem("off", "手动控制", short_label="关闭", tooltip="关闭自动开关机触发", en_label="Off"),
)

BLUETOOTH_MODE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("off", "关闭蓝牙", short_label="关闭", tooltip="完全关闭设备蓝牙模块", en_label="Off"),
    OptionItem("always", "始终开启", short_label="常开", tooltip="任意输入源下均保持蓝牙待连接", en_label="Always"),
    OptionItem("input_only", "仅蓝牙输入", short_label="仅BT", tooltip="仅切换到蓝牙输入源时启用蓝牙", en_label="Input Only"),
)

UAC_MODE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("uac1", "UAC 1.0", short_label="UAC 1", tooltip="免驱兼容模式（适合 PS5 / Switch 等游戏机）", en_label="UAC 1.0"),
    OptionItem("uac2", "UAC 2.0", short_label="UAC 2", tooltip="高清高速音频模式（支持高采样率与 DSD）", en_label="UAC 2.0"),
)


# ---------------------------------------------------------------------------
# 遥控器与机身旋钮动作设置
# ---------------------------------------------------------------------------

REMOTE_ARROW_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("input", "切换输入", short_label="切换输入", tooltip="遥控器左右方向键用于切换输入源", en_label="Input switch"),
    OptionItem("mediaTrack", "上/下一曲", short_label="上/下一曲", tooltip="遥控器左右方向键控制媒体上一曲 / 下一曲（仅 USB 输入时生效）", en_label="Media previous / next track"),
)
REMOTE_ARROW_LABELS: dict[str, str] = {item.value: item.label for item in REMOTE_ARROW_OPTIONS}

REMOTE_MUTE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("mute", "设备静音", short_label="设备静音", tooltip="遥控器静音键始终控制设备硬件静音", en_label="Mute"),
    OptionItem("mediaPlayPause", "播放/暂停", short_label="播放/暂停", tooltip="遥控器静音键发送播放 / 暂停媒体指令（仅 USB 输入时生效）", en_label="Play / pause"),
    OptionItem("adaptive", "自适应", short_label="自适应", tooltip="媒体 / 静音自适应：USB 输入时控制播放/暂停；其他输入时控制设备静音", en_label="Media / mute adaptive"),
)
REMOTE_MUTE_LABELS: dict[str, str] = {item.value: item.label for item in REMOTE_MUTE_OPTIONS}

KNOB_ACTION_IDS: dict[str, int] = {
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

KNOB_ACTION_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("input", "输入切换", tooltip="在 USB 与 OPT 光纤输入间切换", en_label="Input switch"),
    OptionItem("brightness", "亮度切换", tooltip="循环切换屏幕亮度（低 / 中 / 高）", en_label="Brightness"),
    OptionItem("filter", "PCM 滤波器切换", tooltip="按循环范围切换 PCM 数字滤波器", en_label="PCM filter"),
    OptionItem("output", "输出选择", tooltip="按循环范围切换当前输出组合", en_label="Output selection"),
    OptionItem("eq", "本地 PEQ 切换", tooltip="按循环范围切换 OFF / EQ1 / EQ2 / EQ3", en_label="Local PEQ"),
    OptionItem("gain", "增益切换", tooltip="切换耳机低 / 高增益（仅 HP 输出开启时生效）", en_label="Gain"),
    OptionItem("scene", "场景调用", tooltip="按循环范围调用场景预设 C1 / C2 / C3", en_label="Scene recall"),
    OptionItem("displayMode", "常驻显示切换", tooltip="在音量（d-U）与采样率（d-S）常驻显示间切换", en_label="Resident display"),
    OptionItem("peqRoute", "PEQ 应用输出", tooltip="按循环范围切换 PEQ 输出路由（模拟 / 数字 / 全部）", en_label="PEQ output routing"),
    OptionItem("volumeLink", "音量联动", tooltip="开关模拟与光纤输出音量联动（需同时开启且非固定 0 dB）", en_label="Volume link"),
    OptionItem("controlTarget", "音量控制目标", tooltip="在模拟与光纤音量调节目标之间切换", en_label="Volume control target"),
    OptionItem("displayOff", "息屏", tooltip="立即关闭机身显示屏", en_label="Turn display off"),
    OptionItem("mute", "静音", tooltip="切换当前调节目标的静音状态", en_label="Mute"),
    OptionItem("mediaPlayPause", "播放 / 暂停", tooltip="发送媒体播放/暂停指令（仅 USB 输入时生效）", en_label="Play / pause"),
    OptionItem("mediaPrevious", "上一曲", tooltip="发送媒体上一曲指令（仅 USB 输入时生效）", en_label="Previous track"),
    OptionItem("mediaNext", "下一曲", tooltip="发送媒体下一曲指令（仅 USB 输入时生效）", en_label="Next track"),
    OptionItem("none", "无功能", tooltip="按下旋钮不触发任何动作", en_label="No function"),
)

DX5II_KNOB_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("input_select", "输入切换", tooltip="循环切换输入通道", en_label="Input select"),
    OptionItem("output_select", "输出切换", tooltip="循环切换输出通道", en_label="Output select"),
    OptionItem("home_select", "主页样式切换", tooltip="切换常规 / VU / FFT 屏幕主页", en_label="Home page"),
    OptionItem("brightness", "屏幕亮度", tooltip="循环切换屏幕亮度", en_label="Brightness"),
    OptionItem("screen_off", "息屏", tooltip="立即关闭机身屏幕", en_label="Screen off"),
    OptionItem("mute", "静音", tooltip="切换设备静音", en_label="Mute"),
    OptionItem("peq_select", "PEQ 预设切换", tooltip="循环切换机内 PEQ 预设", en_label="PEQ select"),
    OptionItem("power_trigger", "触发开关机切换", tooltip="切换开机触发方式", en_label="Power trigger"),
    OptionItem("pcm_filter", "PCM 滤波器", tooltip="循环切换 PCM 数字滤波器", en_label="PCM filter"),
    OptionItem("headphone_gain", "耳机增益", tooltip="切换耳机低 / 高增益", en_label="Headphone gain"),
    OptionItem("peq_toggle", "PEQ 总开关", tooltip="开启或关闭机内 PEQ", en_label="PEQ toggle"),
    OptionItem("crossfeed_type", "交叉馈送模式", tooltip="切换 Crossfeed 模式", en_label="Crossfeed type"),
    OptionItem("crossfeed_config", "交叉馈送预设", tooltip="切换 Crossfeed 预设", en_label="Crossfeed config"),
    OptionItem("play_pause", "播放 / 暂停", tooltip="发送 USB 媒体播放/暂停", en_label="Play / pause"),
    OptionItem("previous_track", "上一曲", tooltip="发送 USB 媒体上一曲", en_label="Previous track"),
    OptionItem("next_track", "下一曲", tooltip="发送 USB 媒体下一曲", en_label="Next track"),
)

KNOB_ACTION_LABELS: dict[str, str] = {
    **{item.value: item.label for item in KNOB_ACTION_OPTIONS},
    **{item.value: item.label for item in DX5II_KNOB_OPTIONS},
}
KNOB_ACTION_TOOLTIPS: dict[str, str] = {
    **{item.value: item.tooltip for item in KNOB_ACTION_OPTIONS},
    **{item.value: item.tooltip for item in DX5II_KNOB_OPTIONS},
}


# ---------------------------------------------------------------------------
# 循环切换范围 (DX1 II 6 组掩码)
# ---------------------------------------------------------------------------

CYCLE_RANGE_GROUPS: tuple[CycleGroupSpec, ...] = (
    CycleGroupSpec(
        key="output",
        state_field="output_cycle_mask",
        title="输出选择（普通模式）",
        subtitle="普通模式下执行「输出选择」切换时参与循环的组合",
        full_mask=0x7F,
        columns=4,
        items=tuple(
            CycleBitItem(
                bit=1 << idx,
                label=opt.label,
                short_label=opt.short_label,
                tooltip=opt.tooltip,
                value=opt.value,
            )
            for idx, opt in enumerate(OUTPUT_NORMAL_COMBINATIONS)
        ),
    ),
    CycleGroupSpec(
        key="fixedOutput",
        state_field="fixed_output_cycle_mask",
        title="输出选择（0 dB 固定模式）",
        subtitle="开启固定 0 dB 后参与循环的组合（自动排除 HP 耳机）",
        full_mask=0x07,
        columns=3,
        items=tuple(
            CycleBitItem(
                bit=1 << idx,
                label=opt.label,
                short_label=opt.short_label,
                tooltip=opt.tooltip,
                value=opt.value,
            )
            for idx, opt in enumerate(OUTPUT_FIXED_COMBINATIONS)
        ),
    ),
    CycleGroupSpec(
        key="peqRoute",
        state_field="peq_route_cycle_mask",
        title="PEQ 应用输出",
        subtitle="切换 PEQ 路由时参与循环的输出通路",
        full_mask=0x07,
        columns=3,
        items=(
            CycleBitItem(1 << 0, "模拟（LO/HP）", short_label="模拟", tooltip="PEQ 仅应用于模拟输出", value="analog"),
            CycleBitItem(1 << 1, "数字（OPT）", short_label="光纤", tooltip="PEQ 仅应用于光纤输出", value="opt"),
            CycleBitItem(1 << 2, "模拟 + 数字", short_label="全部", tooltip="PEQ 同时应用于模拟与光纤", value="both"),
        ),
    ),
    CycleGroupSpec(
        key="filter",
        state_field="filter_cycle_mask",
        title="PCM 滤波器",
        subtitle="切换滤波器时参与循环的 F-1 ~ F-8 档位",
        full_mask=0xFF,
        columns=4,
        items=tuple(
            CycleBitItem(
                bit=1 << flt.value,
                label=flt.label,
                short_label=flt.code,
                tooltip=f"{flt.full_label}\n{flt.description}",
                value=flt.value,
            )
            for flt in PCM_FILTERS
        ),
    ),
    CycleGroupSpec(
        key="eq",
        state_field="eq_cycle_mask",
        title="本地 PEQ 预设",
        subtitle="切换机内 EQ 时参与循环的预设槽位",
        full_mask=0x0F,
        columns=4,
        items=(
            CycleBitItem(1 << 0, "OFF", short_label="OFF", tooltip="关闭本地 PEQ", value=0),
            CycleBitItem(1 << 1, "EQ1", short_label="EQ1", tooltip="机内 PEQ 槽位 1", value=1),
            CycleBitItem(1 << 2, "EQ2", short_label="EQ2", tooltip="机内 PEQ 槽位 2", value=2),
            CycleBitItem(1 << 3, "EQ3", short_label="EQ3", tooltip="机内 PEQ 槽位 3", value=3),
        ),
    ),
    CycleGroupSpec(
        key="scene",
        state_field="scene_cycle_mask",
        title="场景预设",
        subtitle="切换场景时参与循环的 C1 ~ C3 记忆槽",
        full_mask=0x07,
        columns=3,
        items=(
            CycleBitItem(1 << 0, "C1", short_label="C1", tooltip="场景记忆槽 C1", value=0),
            CycleBitItem(1 << 1, "C2", short_label="C2", tooltip="场景记忆槽 C2", value=1),
            CycleBitItem(1 << 2, "C3", short_label="C3", tooltip="场景记忆槽 C3", value=2),
        ),
    ),
)

CYCLE_RANGE_GROUP_MAP: dict[str, CycleGroupSpec] = {g.key: g for g in CYCLE_RANGE_GROUPS}


# ---------------------------------------------------------------------------
# 多机型注册表（DeviceProfile）
# ---------------------------------------------------------------------------

DEVICE_PROFILES: Dict[str, DeviceProfile] = {
    "dx1ii": DeviceProfile(
        family="dx1ii",
        model_name="TOPPING DX1 II",
        short_name="DX1 II",
        output_mode="bitmask",
        input_options=INPUT_OPTIONS,
        output_options=OUTPUT_NORMAL_COMBINATIONS,
        gain_kind="hp_gain",
        supports_fixed_0db=True,
        supports_mic=True,
        supports_vu=True,
        vu_channels=3,
        supports_crossfeed=False,
        pcm_filter_count=8,
        supports_opt_balance=True,
        supports_opt_input_mode=True,
        supports_cycle_ranges=True,
        supports_peq_route=True,
        supports_polarity=False,
        supports_volume_step=False,
        supports_power_trigger=False,
        supports_home_page=False,
        supports_bluetooth_mode=False,
        supports_uac_mode=False,
        scene_count=3,
        peq_slot_count=3,
        volume_min_db=-99.0,
        volume_max_db=0.0,
        brightness_options=BRIGHTNESS_OPTIONS,
        auto_screen_off_options=AUTO_SCREEN_OFF_OPTIONS,
        auto_standby_options=AUTO_STANDBY_OPTIONS,
        knob_options=KNOB_ACTION_OPTIONS,
        supports_knob_double=True,
        supports_knob_test=True,
        supports_resident_display=True,
        supports_remote_arrow=True,
        supports_remote_mute=True,
        supports_peq_factory_reset=True,
    ),
    "dx5ii": DeviceProfile(
        family="dx5ii",
        model_name="TOPPING DX5 II",
        short_name="DX5 II",
        output_mode="enum",
        input_options=GEN2_4_INPUT_OPTIONS,
        output_options=DX5II_OUTPUT_OPTIONS,
        gain_kind="hp_gain",
        supports_fixed_0db=True,
        supports_mic=False,
        supports_vu=True,
        vu_channels=2,
        supports_crossfeed=True,
        pcm_filter_count=8,
        supports_opt_balance=False,
        supports_opt_input_mode=True,
        supports_cycle_ranges=False,
        supports_peq_route=False,
        supports_polarity=True,
        supports_volume_step=True,
        supports_power_trigger=True,
        supports_home_page=True,
        supports_bluetooth_mode=True,
        supports_uac_mode=True,
        scene_count=2,
        peq_slot_count=10,
        volume_min_db=-99.0,
        volume_max_db=0.0,
        brightness_options=BRIGHTNESS_OPTIONS,
        auto_screen_off_options=DX5II_SCREEN_OFF_OPTIONS,
        auto_standby_options=(),
        knob_options=DX5II_KNOB_OPTIONS,
        supports_knob_double=True,
        supports_knob_test=False,
        supports_resident_display=False,
        supports_remote_arrow=False,
        supports_remote_mute=False,
        supports_peq_factory_reset=False,
    ),
    "e50ii": DeviceProfile(
        family="e50ii",
        model_name="TOPPING E50 II",
        short_name="E50 II",
        output_mode="enum",
        input_options=GEN2_4_INPUT_OPTIONS,
        output_options=E50II_OUTPUT_OPTIONS,
        gain_kind="output_level",
        supports_fixed_0db=True,
        supports_mic=False,
        supports_vu=True,
        vu_channels=2,
        supports_crossfeed=False,
        pcm_filter_count=6,
        supports_opt_balance=False,
        supports_opt_input_mode=False,
        supports_cycle_ranges=False,
        supports_peq_route=False,
        supports_polarity=True,
        supports_volume_step=False,
        supports_power_trigger=False,
        supports_home_page=False,
        supports_bluetooth_mode=True,
        supports_uac_mode=True,
        scene_count=2,
        peq_slot_count=3,
        volume_min_db=-99.0,
        volume_max_db=0.0,
        brightness_options=BRIGHTNESS_OPTIONS,
        auto_screen_off_options=AUTO_SCREEN_OFF_OPTIONS,
        auto_standby_options=AUTO_STANDBY_OPTIONS,
        knob_options=(),
        supports_knob_double=False,
        supports_knob_test=False,
        supports_resident_display=True,
        supports_remote_arrow=False,
        supports_remote_mute=False,
        supports_peq_factory_reset=False,
    ),
    "dx9d": DeviceProfile(
        family="dx9d",
        model_name="TOPPING DX9 Discrete",
        short_name="DX9 Discrete",
        output_mode="enum",
        input_options=FLAGSHIP_8_INPUT_OPTIONS,
        output_options=DX9D_OUTPUT_OPTIONS,
        gain_kind="hp_gain",
        supports_fixed_0db=True,
        supports_mic=False,
        supports_vu=True,
        vu_channels=2,
        supports_crossfeed=True,
        pcm_filter_count=0,
        supports_opt_balance=False,
        supports_opt_input_mode=False,
        supports_cycle_ranges=False,
        supports_peq_route=False,
        supports_polarity=True,
        supports_volume_step=True,
        supports_power_trigger=True,
        supports_home_page=True,
        supports_bluetooth_mode=True,
        supports_uac_mode=True,
        scene_count=2,
        peq_slot_count=10,
        volume_min_db=-99.0,
        volume_max_db=0.0,
        brightness_options=BRIGHTNESS_WITH_AUTO_OPTIONS,
        auto_screen_off_options=(),
        auto_standby_options=(),
        knob_options=(),
        supports_knob_double=False,
        supports_knob_test=False,
        supports_resident_display=False,
        supports_remote_arrow=False,
        supports_remote_mute=False,
        supports_peq_factory_reset=False,
    ),
    "d900": DeviceProfile(
        family="d900",
        model_name="TOPPING D900",
        short_name="D900",
        output_mode="enum",
        input_options=FLAGSHIP_8_INPUT_OPTIONS,
        output_options=D900_OUTPUT_OPTIONS,
        gain_kind="output_level",
        supports_fixed_0db=False,
        supports_mic=False,
        supports_vu=True,
        vu_channels=2,
        supports_crossfeed=True,
        pcm_filter_count=0,
        supports_opt_balance=False,
        supports_opt_input_mode=False,
        supports_cycle_ranges=False,
        supports_peq_route=False,
        supports_polarity=True,
        supports_volume_step=True,
        supports_power_trigger=True,
        supports_home_page=True,
        supports_bluetooth_mode=True,
        supports_uac_mode=True,
        scene_count=2,
        peq_slot_count=10,
        volume_min_db=-99.0,
        volume_max_db=8.0,
        brightness_options=BRIGHTNESS_WITH_AUTO_OPTIONS,
        auto_screen_off_options=(),
        auto_standby_options=(),
        knob_options=(),
        supports_knob_double=False,
        supports_knob_test=False,
        supports_resident_display=False,
        supports_remote_arrow=False,
        supports_remote_mute=False,
        supports_peq_factory_reset=False,
    ),
}

SUPPORTED_FAMILIES: Tuple[str, ...] = ("dx1ii", "dx5ii", "e50ii", "dx9d", "d900")


def get_device_profile(family: str) -> DeviceProfile:
    """获取指定拓品机型的能力描述符（默认回退至 DX1 II）。"""
    return DEVICE_PROFILES.get(str(family or "dx1ii").lower(), DEVICE_PROFILES["dx1ii"])


# ---------------------------------------------------------------------------
# 设备状态、协议模式与 Extra 标签页定义
# ---------------------------------------------------------------------------

DEVICE_UI_STATE_LABELS: dict[str, str] = {
    "boot": "启动中",
    "working": "正常运行",
    "standby": "待机中",
    "config": "设置菜单中",
    "save": "正在保存",
    "factoryReset": "恢复出厂中",
    "error": "设备异常",
    "version": "版本显示中",
    "eqFactory": "重置 PEQ 中",
    "irTest": "红外测试中",
    "irTestPower": "红外电源测试中",
    "screenOff": "息屏运行中",
}

PROTOCOL_MODE_LABELS: dict[str, str] = {
    "next": "Next 协议 (完整功能)",
    "legacy": "Legacy 兼容模式",
    "dx5ii": "DX5 II HID 协议",
    "e50ii": "E50 II HID 协议",
    "dx9d": "DX9 Discrete HID 协议",
    "d900": "D900 HID 协议",
    "unknown": "未识别",
}

EXTRA_TAB_ITEMS: tuple[OptionItem, ...] = (
    OptionItem("audio", "音频", short_label="音频", tooltip="PCM 滤波器、声道平衡、数字输入与相位设置", en_label="Audio"),
    OptionItem("display", "显示电源", short_label="显示电源", tooltip="屏幕亮度、主页样式、自动息屏与电源触发", en_label="Display"),
    OptionItem("controls", "按键遥控", short_label="按键遥控", tooltip="机身旋钮映射、遥控器与蓝牙 / UAC 设置", en_label="Controls"),
    OptionItem("cycle", "循环范围", short_label="循环范围", tooltip="自定义各快捷切换动作的循环候选项", en_label="Cycle"),
    OptionItem("device", "设备系统", short_label="设备系统", tooltip="固件/硬件信息、模拟设备预览、重连与恢复出厂", en_label="Device"),
)


# ---------------------------------------------------------------------------
# 工具提示与弹窗确认文案
# ---------------------------------------------------------------------------

TOOLTIPS: dict[str, str] = {
    "balance_reset": "点击居中归零 (0.0 dB)",
    "balance_left": "向左微调 0.5 dB (1 格)",
    "balance_right": "向右微调 0.5 dB (1 格)",
    "knob_test_single": "向设备发送一次「旋钮单击」事件以即时测试当前动作",
    "knob_test_double": "向设备发送一次「旋钮双击」事件以即时测试当前动作",
    "usb_only": "仅 USB 输入时生效",
    "remote_adaptive": "USB 输入时控制播放/暂停；其他输入时控制设备静音",
    "cycle_keep_one": "每类循环范围至少保留 1 项，无法取消最后一项",
    "legacy_limited": "当前设备运行在 Legacy 兼容模式，部分高级设置不可用",
    "standby_locked": "设备处于待机状态，请先唤醒设备后再调整参数",
    "scene_help": "支持保存设备场景预设，包含输入、输出、音量、增益、滤波器与 PEQ 选择。",
}

DIALOG_TEXTS: dict[str, str] = {
    "fixed_enable_title": "确认开启固定 0 dB / 纯解码输出",
    "fixed_enable_body": (
        "开启后线路输出将切换为固定 0 dB 满幅输出（DAC 模式），本机无法调节线路音量。"
        "请务必先调低后级功放或有源音箱音量，再确认开启。"
    ),
    "fixed_disable_title": "确认关闭固定 0 dB / 切回前级可调音量",
    "fixed_disable_body": "关闭后将恢复可调音量前级输出模式。当前静音状态保持不变。",
    "scene_save_title": "保存到场景 {scene}",
    "scene_save_body": "将使用当前设备参数覆盖场景 {scene}。",
    "scene_save_fixed_warning": "警告：当前处于固定 0 dB / DAC 模式！保存后日后调用该场景将直接恢复 0 dB 满音量输出。",
    "factory_reset_title": "恢复出厂设置",
    "factory_reset_warning": "高危操作警告：将立即清空并重置设备的输出、显示、遥控器、旋钮与场景设置！",
    "factory_reset_body": "执行后设备将短暂重启并重新同步参数；若需保留自定义 PEQ 调音，请勿勾选下方选项。",
    "factory_reset_include_peq": "同时重置机内 PEQ 预设（将清除设备中保存的自定义曲线）",
    "factory_reset_confirm": "确认恢复出厂设置",
    "factory_reset_cancel": "取消",
}


# ---------------------------------------------------------------------------
# 辅助格式化与校验函数
# ---------------------------------------------------------------------------


def get_pcm_filter(index: int) -> PcmFilterItem:
    return PCM_FILTER_BY_VALUE.get(index, PCM_FILTERS[0])


def format_output_mask(mask: int) -> str:
    parts: list[str] = []
    if mask & OUTPUT_BIT_LO:
        parts.append("LO")
    if mask & OUTPUT_BIT_HP:
        parts.append("HP")
    if mask & OUTPUT_BIT_OPT:
        parts.append("OPT")
    return " + ".join(parts) if parts else "无输出"


def format_output_code(mask: int) -> str:
    return (
        ("L" if (mask & OUTPUT_BIT_LO) else "-")
        + ("H" if (mask & OUTPUT_BIT_HP) else "-")
        + ("P" if (mask & OUTPUT_BIT_OPT) else "-")
    )


def format_output_label(family: str, output_mask: int, output_mode_id: str) -> str:
    """跨机型输出状态短标签。"""
    if family == "dx1ii":
        return format_output_mask(output_mask)
    prof = get_device_profile(family)
    for opt in prof.output_options:
        if opt.value == output_mode_id:
            return opt.display_short
    return output_mode_id.upper() if output_mode_id else "--"


def format_balance(value: int, *, compact: bool = False) -> str:
    clamped = max(BALANCE_MIN, min(BALANCE_MAX, int(value)))
    if clamped == 0:
        return "居中" if compact else "居中 (0.0 dB)"
    side = "L" if clamped < 0 else "R"
    steps = abs(clamped)
    db_val = steps * BALANCE_STEP_DB
    if compact:
        return f"{side} {steps} ({db_val:.1f}dB)"
    return f"{side} {steps}  ·  {db_val:.1f} dB"


def count_mask_bits(mask: int, full_mask: int | None = None) -> int:
    effective = (int(mask) & full_mask) if full_mask is not None else int(mask)
    return max(0, effective).bit_count()


def can_toggle_cycle_bit(current_mask: int, bit: int, full_mask: int) -> bool:
    next_mask = (int(current_mask) ^ int(bit)) & int(full_mask)
    return next_mask != 0
