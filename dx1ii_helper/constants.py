"""Topping DX1 II (Next / Legacy) 官方中文常量词典、选项枚举与提示文案。

本模块严格基于 Topping Tune 官方 DX1 II Next 协议与中文界面词条整理，
不依赖 PySide6 或任何第三方库，供主窗口、Extra 扩展窗口、协议层与测试复用。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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
        """带编号的官方中文名称，如 `F-1 最小相位`。"""
        return f"{self.code} {self.name_zh}"

    @property
    def full_label(self) -> str:
        """中英文对照完整名称。"""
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


# ---------------------------------------------------------------------------
# 设备硬件与位掩码基础常量
# ---------------------------------------------------------------------------

DEVICE_MODEL_NAME = "TOPPING DX1 II"
DEVICE_SHORT_NAME = "DX1 II"
USB_VID = 0x152A
USB_PID = 0x8750

# 输出路由掩码位 (与协议 outputMask 一致)
OUTPUT_BIT_LO = 1  # 线路输出 (RCA Line Out)
OUTPUT_BIT_HP = 2  # 耳机输出 (Headphone Out)
OUTPUT_BIT_OPT = 4  # 光纤数字输出 (Optical Out)
OUTPUT_MASK_ALL = OUTPUT_BIT_LO | OUTPUT_BIT_HP | OUTPUT_BIT_OPT  # 7

# 声道平衡范围：每步 0.5 dB，-19 (-9.5 dB 偏左) ~ 0 (居中) ~ +19 (+9.5 dB 偏右)
BALANCE_MIN = -19
BALANCE_MAX = 19
BALANCE_STEP_DB = 0.5


# ---------------------------------------------------------------------------
# 高频控制枚举 (主窗 & Extra 共用)
# ---------------------------------------------------------------------------

INPUT_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("usb", "USB 输入", short_label="USB", tooltip="USB 音频输入", en_label="USB"),
    OptionItem("opt", "OPT 光纤", short_label="OPT", tooltip="光纤数字输入 (Optical)", en_label="OPT"),
)
INPUT_LABELS: dict[str, str] = {item.value: item.label for item in INPUT_OPTIONS}

GAIN_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(False, "低增益 (L)", short_label="低增益", tooltip="耳机低增益输出，适合高灵敏度耳塞/耳机", en_label="Low Gain"),
    OptionItem(True, "高增益 (H)", short_label="高增益", tooltip="耳机高增益输出，适合高阻抗或低灵敏度头戴耳机", en_label="High Gain"),
)
GAIN_LABELS: dict[bool, str] = {item.value: item.label for item in GAIN_OPTIONS}

PEQ_ROUTE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem("analog", "模拟（LO / HP）", short_label="模拟", tooltip="PEQ 仅作用于模拟线路与耳机输出", en_label="Analog (LO / HP)"),
    OptionItem("opt", "数字（OPT）", short_label="光纤", tooltip="PEQ 仅作用于光纤数字输出", en_label="Digital (OPT)"),
    OptionItem("both", "模拟 + 数字", short_label="全部", tooltip="PEQ 同时作用于模拟（LO / HP）与光纤（OPT）输出", en_label="Analog + digital"),
)
PEQ_ROUTE_LABELS: dict[str, str] = {item.value: item.label for item in PEQ_ROUTE_OPTIONS}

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

# 普通模式 7 种输出组合，顺序严格匹配固件 outputCycleMask 的 bit 0..6
OUTPUT_NORMAL_COMBINATIONS: tuple[OptionItem, ...] = (
    OptionItem(1, "LO", short_label="LO", tooltip="仅线路输出 (L--)", en_label="L--"),
    OptionItem(2, "HP", short_label="HP", tooltip="仅耳机输出 (-H-)", en_label="-H-"),
    OptionItem(4, "OPT", short_label="OPT", tooltip="仅光纤输出 (--P)", en_label="--P"),
    OptionItem(3, "LO + HP", short_label="LO+HP", tooltip="线路 + 耳机同时输出 (LH-)", en_label="LH-"),
    OptionItem(5, "LO + OPT", short_label="LO+OPT", tooltip="线路 + 光纤同时输出 (L-P)", en_label="L-P"),
    OptionItem(6, "HP + OPT", short_label="HP+OPT", tooltip="耳机 + 光纤同时输出 (-HP)", en_label="-HP"),
    OptionItem(7, "LO + HP + OPT", short_label="全部", tooltip="线路 + 耳机 + 光纤全部输出 (LHP)", en_label="LHP"),
)

# 0dB 固定模式 3 种输出组合（不包含 HP），顺序严格匹配固件 fixedOutputCycleMask 的 bit 0..2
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
# 光纤输入模式、显示与电源设置
# ---------------------------------------------------------------------------

OPT_INPUT_MODE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(
        0,
        "OPT d-1 (默认)",
        short_label="d-1 默认",
        tooltip="模式 1（标准模式）：适用于电脑声卡、播放器等标准光纤信号源",
        en_label="OPT d-1 (Mode 1)",
    ),
    OptionItem(
        1,
        "OPT d-2 (兼容性增强)",
        short_label="d-2 兼容",
        tooltip="模式 2（兼容模式）：当电视、游戏机或机顶盒光纤输入出现断音/失锁时开启",
        en_label="OPT d-2 (Mode 2)",
    ),
)
OPT_INPUT_MODE_LABELS: dict[int, str] = {item.value: item.label for item in OPT_INPUT_MODE_OPTIONS}

BRIGHTNESS_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(1, "低", short_label="低", tooltip="屏幕亮度档位 1（低）", en_label="Low (1)"),
    OptionItem(2, "中", short_label="中", tooltip="屏幕亮度档位 2（中）", en_label="Medium (2)"),
    OptionItem(3, "高", short_label="高", tooltip="屏幕亮度档位 3（高）", en_label="High (3)"),
)
BRIGHTNESS_LABELS: dict[int, str] = {item.value: item.label for item in BRIGHTNESS_OPTIONS}

AUTO_SCREEN_OFF_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(5, "5 秒", short_label="5秒", tooltip="无操作 5 秒后自动息屏", en_label="5 s"),
    OptionItem(10, "10 秒", short_label="10秒", tooltip="无操作 10 秒后自动息屏", en_label="10 s"),
    OptionItem(30, "30 秒", short_label="30秒", tooltip="无操作 30 秒后自动息屏", en_label="30 s"),
    OptionItem(60, "60 秒", short_label="60秒", tooltip="无操作 60 秒后自动息屏", en_label="60 s"),
    OptionItem("off", "永不", short_label="永不", tooltip="屏幕常亮，不自动息屏", en_label="Never"),
)
AUTO_SCREEN_OFF_LABELS: dict[Any, str] = {item.value: item.label for item in AUTO_SCREEN_OFF_OPTIONS}

DISPLAY_MODE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(
        "volume",
        "音量（d-U）",
        short_label="音量",
        tooltip="机身屏幕常驻显示当前输出音量 (d-U)",
        en_label="Volume (d-U)",
    ),
    OptionItem(
        "sampleRate",
        "采样率（d-S）",
        short_label="采样率",
        tooltip="机身屏幕常驻显示当前音频采样率 (d-S)",
        en_label="Sample rate (d-S)",
    ),
)
DISPLAY_MODE_LABELS: dict[str, str] = {item.value: item.label for item in DISPLAY_MODE_OPTIONS}

AUTO_STANDBY_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(1, "1 分钟", short_label="1分", tooltip="无有效信号 1 分钟后自动待机", en_label="1 min"),
    OptionItem(5, "5 分钟", short_label="5分", tooltip="无有效信号 5 分钟后自动待机", en_label="5 min"),
    OptionItem(10, "10 分钟", short_label="10分", tooltip="无有效信号 10 分钟后自动待机", en_label="10 min"),
    OptionItem("off", "永不", short_label="永不", tooltip="关闭自动待机，保持开机状态", en_label="Never"),
)
AUTO_STANDBY_LABELS: dict[Any, str] = {item.value: item.label for item in AUTO_STANDBY_OPTIONS}


# ---------------------------------------------------------------------------
# 遥控器与机身旋钮动作设置 (17 种完整功能)
# ---------------------------------------------------------------------------

REMOTE_ARROW_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(
        "input",
        "切换输入",
        short_label="切换输入",
        tooltip="遥控器左右方向键用于切换 USB / OPT 输入源",
        en_label="Input switch",
    ),
    OptionItem(
        "mediaTrack",
        "上/下一曲",
        short_label="上/下一曲",
        tooltip="遥控器左右方向键控制媒体上一曲 / 下一曲（仅 USB 输入时生效）",
        en_label="Media previous / next track",
    ),
)
REMOTE_ARROW_LABELS: dict[str, str] = {item.value: item.label for item in REMOTE_ARROW_OPTIONS}

REMOTE_MUTE_OPTIONS: tuple[OptionItem, ...] = (
    OptionItem(
        "mute",
        "设备静音",
        short_label="设备静音",
        tooltip="遥控器静音键始终控制设备硬件静音",
        en_label="Mute",
    ),
    OptionItem(
        "mediaPlayPause",
        "播放/暂停",
        short_label="播放/暂停",
        tooltip="遥控器静音键发送播放 / 暂停媒体指令（仅 USB 输入时生效）",
        en_label="Play / pause",
    ),
    OptionItem(
        "adaptive",
        "自适应",
        short_label="自适应",
        tooltip="媒体 / 静音自适应：USB 输入时控制播放/暂停；OPT 输入时控制设备静音",
        en_label="Media / mute adaptive",
    ),
)
REMOTE_MUTE_LABELS: dict[str, str] = {item.value: item.label for item in REMOTE_MUTE_OPTIONS}

# 全部 17 种旋钮单击 / 双击功能（协议 ID 与官方 UI 显示顺序完整对应）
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

KNOB_ACTION_LABELS: dict[str, str] = {item.value: item.label for item in KNOB_ACTION_OPTIONS}
KNOB_ACTION_TOOLTIPS: dict[str, str] = {item.value: item.tooltip for item in KNOB_ACTION_OPTIONS}


# ---------------------------------------------------------------------------
# 循环切换范围 (Cycle Range) 6 组掩码位定义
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
    "unknown": "未识别",
}

EXTRA_TAB_ITEMS: tuple[OptionItem, ...] = (
    OptionItem("audio", "音频", short_label="音频", tooltip="PCM 滤波器、模拟/光纤声道平衡与光纤输入模式", en_label="Audio"),
    OptionItem("display", "显示电源", short_label="显示电源", tooltip="屏幕亮度、自动息屏、常驻显示与自动待机", en_label="Display"),
    OptionItem("controls", "按键遥控", short_label="按键遥控", tooltip="机身旋钮单击/双击功能与红外遥控器按键映射", en_label="Controls"),
    OptionItem("cycle", "循环范围", short_label="循环范围", tooltip="自定义各快捷切换动作的循环候选项", en_label="Cycle"),
    OptionItem("device", "设备系统", short_label="设备系统", tooltip="固件/硬件信息、连接诊断与恢复出厂设置", en_label="Device"),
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
    "remote_adaptive": "USB 输入时控制播放/暂停；OPT 输入时控制设备静音",
    "cycle_keep_one": "每类循环范围至少保留 1 项，无法取消最后一项",
    "legacy_limited": "当前设备运行在 Legacy 兼容模式，部分 DX1 II Next 高级设置不可用",
    "standby_locked": "设备处于待机状态，请先唤醒设备后再调整参数",
    "scene_help": "支持保存三组预设（C1–C3），包含输入、输出、音量、增益、滤波器与本地 PEQ 选择（不保存静音状态）。",
}

DIALOG_TEXTS: dict[str, str] = {
    "fixed_enable_title": "确认开启固定 0 dB 输出",
    "fixed_enable_body": (
        "开启后耳机输出 (HP) 将不可用，线路 (LO) 与光纤 (OPT) 输出音量将固定为 0 dB 满幅输出，"
        "本机无法调节音量。请务必先调低后级功放或有源音箱音量，再确认开启。"
    ),
    "fixed_disable_title": "确认关闭固定 0 dB 输出",
    "fixed_disable_body": (
        "关闭后将恢复开启前的输出组合、音量及联动状态，可能重新启用耳机输出。当前静音状态保持不变。"
    ),
    "scene_save_title": "保存到场景 {scene}",
    "scene_save_body": "将使用当前设备参数覆盖场景 {scene}。场景不保存静音状态。",
    "scene_save_fixed_warning": "警告：当前处于固定 0 dB 模式！保存后日后调用该场景将直接恢复 0 dB 满音量输出。",
    "factory_reset_title": "恢复出厂设置",
    "factory_reset_warning": "高危操作警告：将立即清空并重置设备的输出、显示、遥控器、旋钮、循环范围和 C1–C3 场景设置！",
    "factory_reset_body": "执行后设备将短暂重启并重新同步参数；若需要保留机内自定义 PEQ 调音，请勿勾选下方选项。",
    "factory_reset_include_peq": "同时重置机内 PEQ 预设（将清除设备中保存的 EQ1–EQ3 曲线）",
    "factory_reset_confirm": "确认恢复出厂设置",
    "factory_reset_cancel": "取消",
}


# ---------------------------------------------------------------------------
# 辅助格式化与校验函数
# ---------------------------------------------------------------------------


def get_pcm_filter(index: int) -> PcmFilterItem:
    """安全获取 PCM 滤波器条目（越界时回退到 F-1）。"""
    return PCM_FILTER_BY_VALUE.get(index, PCM_FILTERS[0])


def format_output_mask(mask: int) -> str:
    """将输出位掩码格式化为人类可读标签，例如 7 -> 'LO + HP + OPT'。"""
    parts: list[str] = []
    if mask & OUTPUT_BIT_LO:
        parts.append("LO")
    if mask & OUTPUT_BIT_HP:
        parts.append("HP")
    if mask & OUTPUT_BIT_OPT:
        parts.append("OPT")
    return " + ".join(parts) if parts else "无输出"


def format_output_code(mask: int) -> str:
    """将输出位掩码格式化为三位简码，例如 3 -> 'LH-'。"""
    return (
        ("L" if (mask & OUTPUT_BIT_LO) else "-")
        + ("H" if (mask & OUTPUT_BIT_HP) else "-")
        + ("P" if (mask & OUTPUT_BIT_OPT) else "-")
    )


def format_balance(value: int, *, compact: bool = False) -> str:
    """格式化声道平衡值（-19 ~ 0 ~ +19，每步 0.5 dB）。"""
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
    """统计循环掩码中已启用的项数。"""
    effective = (int(mask) & full_mask) if full_mask is not None else int(mask)
    return max(0, effective).bit_count()


def can_toggle_cycle_bit(current_mask: int, bit: int, full_mask: int) -> bool:
    """判断翻转某一位后是否仍至少保留 1 个有效位。"""
    next_mask = (int(current_mask) ^ int(bit)) & int(full_mask)
    return next_mask != 0
