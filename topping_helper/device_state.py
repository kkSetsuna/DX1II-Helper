"""Topping-Helper 多机型不可变设备状态快照模型。

所有状态对象使用 `@dataclass(frozen=True)`，安全跨线程传递给 PySide6 UI 渲染层。
完整保留 DX1 II Next / Legacy 全部字段，并统一扩展 DX5 II / E50 II / DX9 Discrete / D900 状态。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple, Union

from .constants import format_output_label, get_device_profile
from .protocol import (
    DEFAULT_ANALOG_VOLUME_RAW,
    DX5II_LINE_OUTPUT_IDS,
    DX9D_LINE_OUTPUT_IDS,
    OutputBit,
    VOLUME_RAW_MAX,
    format_db_value,
    format_sample_rate,
    format_volume_db,
    has_analog_output,
    has_opt_output,
    volume_raw_to_db,
)


@dataclass(frozen=True)
class VuChannelState:
    """单通道实时 VU 电平快照。"""

    state: int = 0            # 0=inactive, 1=active, 2=muted/idle, 3=error
    height: float = 0.0       # 0.0..1.0 归一化电平条高度
    db: float = -60.0         # -60.0..0.0 dBFS
    muted: bool = False
    overload: bool = False
    overload_until: float = 0.0
    received_at: float = 0.0


@dataclass(frozen=True)
class VuSnapshot:
    """实时 VU 表状态快照（DX1 II: L / R / MIC；Gen2: L / R）。"""

    supported: bool = False
    subscribed: bool = False
    source: str = "analog"
    left: VuChannelState = VuChannelState()
    right: VuChannelState = VuChannelState()
    mic: VuChannelState = VuChannelState()
    meter_epoch: int = 0

    @property
    def channels(self) -> Tuple[VuChannelState, VuChannelState, VuChannelState]:
        return (self.left, self.right, self.mic)


@dataclass(frozen=True)
class FixedRestoreSnapshot:
    """DX1 II 退出 0dB 固定输出模式时用于恢复的快照。"""

    valid: bool = False
    output_mask: int = int(OutputBit.ALL)
    volume_linked: bool = False
    control_target: str = "analog"
    analog_muted: bool = False
    opt_muted: bool = False
    hp_volume: int = DEFAULT_ANALOG_VOLUME_RAW
    lo_volume: int = DEFAULT_ANALOG_VOLUME_RAW
    lo_hp_volume: int = DEFAULT_ANALOG_VOLUME_RAW
    opt_volume: int = VOLUME_RAW_MAX


@dataclass(frozen=True)
class MicState:
    """DX1 II 硬件麦克风控制状态。"""

    mode: str = "probing"          # "probing" | "device" | "legacy" | "unavailable"
    supported: bool = False
    fresh: bool = False
    volume: int = 0                # 0..100
    muted: bool = False
    gain_ready: bool = False
    physical_available: bool = False
    effective_gate: bool = False
    opt_input_blocked: bool = False
    volume_clears_mute: bool = False
    save_state: int = 0
    saved_volume: Optional[int] = None
    sequence: Optional[int] = None
    error: Optional[str] = None

    @property
    def can_control(self) -> bool:
        return (
            self.mode == "device"
            and self.supported
            and self.gain_ready
            and not self.opt_input_blocked
        )


@dataclass(frozen=True)
class DeviceState:
    """Topping 多机型完整不可变状态快照。"""

    # 连接、机型与协议状态
    connected: bool = False
    is_simulated: bool = False
    device_family: str = "dx1ii"       # "dx1ii" | "dx5ii" | "e50ii" | "dx9d" | "d900"
    sync_status: str = "disconnected"  # "disconnected" | "syncing" | "ready" | "incomplete"
    protocol_mode: str = "next"        # "next" | "legacy" | "dx5ii" | "e50ii" | "dx9d" | "d900"
    web_feature_flag: Optional[int] = None
    last_error: Optional[str] = None

    # 设备信息与版本
    model_name: str = "DX1 II"
    serial_number: Optional[str] = None
    device_id: Optional[int] = None
    hardware_version: Optional[str] = None
    software_version: Optional[str] = None
    uac1_version: Optional[str] = None
    uac2_version: Optional[str] = None

    # 音频信号与输入锁定
    sample_rate: Optional[int] = None
    sample_format: Optional[str] = None  # "PCM" | "DSD" | None
    usb_locked: Optional[bool] = None
    opt_locked: Optional[bool] = None

    # 工作与待机状态
    device_ui_state: str = "working"
    standby: bool = False
    screen_awake: bool = True

    # 输入与输出路由
    input_source: str = "usb"
    output_mask: int = int(OutputBit.HP)                  # DX1 II 位掩码
    output_mode_id: str = "all"                           # Gen2 枚举输出
    fixed_output_mask: int = int(OutputBit.LO | OutputBit.OPT)
    fixed_0db: bool = False                               # DX1 II fixed_0db / Gen2 DAC 模式
    line_mode: str = "preamp"                             # "preamp" | "dac"
    fixed_restore_snapshot: Optional[FixedRestoreSnapshot] = None

    # 音量、控制目标与静音
    hp_volume: int = DEFAULT_ANALOG_VOLUME_RAW
    lo_volume: int = DEFAULT_ANALOG_VOLUME_RAW
    lo_hp_volume: int = DEFAULT_ANALOG_VOLUME_RAW
    opt_volume: int = VOLUME_RAW_MAX
    volume_db: float = -32.0                              # Gen2 权威音量 (dB)
    volume_step: str = "half_db"                          # "half_db" | "one_db"
    control_target: str = "analog"                        # "analog" | "opt"
    volume_linked: bool = False
    analog_muted: bool = False
    opt_muted: bool = False

    # 增益 / 输出电平与 PEQ / Crossfeed
    high_gain: bool = False
    output_level: str = "4V"                              # "4V" | "5V" (E50 II / D900)
    peq_route: str = "analog"                             # DX1 II: "analog" | "opt" | "both"
    peq_enabled: bool = False                             # Gen2 PEQ 总开关
    eq_index: int = 0                                     # 0=OFF, 1..N=EQ1..EQN
    peq_names: Tuple[str, ...] = ("EQ1", "EQ2", "EQ3")
    peq_loaded: bool = False

    crossfeed_type: str = "off"                           # "off" | "convolution" | "simple"
    crossfeed_conv: str = "c1"                            # "c1" | "c2"
    crossfeed_simple: str = "s1"                          # "s1" | "s2" | "s3" | "s4"

    # 滤波器、声道平衡、相位与数字输入模式
    pcm_filter: int = 4                                   # 0..7 (F-1..F-8)
    analog_balance: int = 0                               # -19..+19 (每步 0.5 dB)
    opt_balance: int = 0                                  # -19..+19 (DX1 II)
    opt_input_mode: int = 0                               # 0=模式1, 1=模式2
    polarity: str = "normal"                              # "normal" | "reverse"

    # 显示与电源设置
    brightness: int = 2                                   # 1=低, 2=中, 3=高, 4=自动
    auto_screen_off: Union[int, str] = 10                 # 5 | 10 | 30 | 60 | "off"
    display_mode: str = "volume"                          # "volume" | "sampleRate"
    home_page: str = "normal"                             # "normal" | "vu" | "fft"
    auto_standby: Union[int, str] = 5                     # 1 | 5 | 10 | "off"
    power_trigger: str = "signal"                         # "signal" | "trigger12v" | "off"

    # 遥控器、蓝牙、UAC 与旋钮按键
    remote_enabled: bool = True
    remote_arrow_action: str = "input"
    remote_mute_action: str = "mute"
    bluetooth_mode: str = "always"                        # "off" | "always" | "input_only"
    uac_mode: str = "uac2"                                # "uac1" | "uac2"
    knob_single_action: str = "input"
    knob_double_action: str = "output"
    knob_event_capabilities: int = 3

    # DX1 II 旋钮循环范围掩码
    output_cycle_mask: int = 112
    fixed_output_cycle_mask: int = 7
    peq_route_cycle_mask: int = 7
    filter_cycle_mask: int = 255
    eq_cycle_mask: int = 15
    scene_cycle_mask: int = 7

    # 场景 C1-C3 (DX1 II) / C1-C2 (Gen2)
    current_scene: Optional[int] = None

    # DX1 II Legacy 兼容字段
    legacy_lineout_mode: int = 0
    legacy_eq_follow: bool = False
    legacy_volume_follow: bool = False

    # 硬件麦克风与实时 VU
    mic: MicState = MicState()
    vu: VuSnapshot = VuSnapshot()

    # ------------------------------------------------------------------
    # 跨机型统一派生属性
    # ------------------------------------------------------------------

    @property
    def profile(self):
        return get_device_profile(self.device_family)

    @property
    def is_dx1ii(self) -> bool:
        return self.device_family == "dx1ii"

    @property
    def has_analog_output(self) -> bool:
        if not self.is_dx1ii:
            return True
        return has_analog_output(self.output_mask)

    @property
    def has_hp_output(self) -> bool:
        if self.is_dx1ii:
            return bool(self.output_mask & OutputBit.HP)
        if self.device_family == "dx5ii":
            return self.output_mode_id in ("all", "hp_all", "hp_single", "hp_balanced")
        if self.device_family == "dx9d":
            return self.output_mode_id in ("all", "hp_all", "hp_635", "hp_44", "hp_xlr4")
        return False

    @property
    def has_lo_output(self) -> bool:
        if self.is_dx1ii:
            return bool(self.output_mask & OutputBit.LO)
        if self.device_family == "dx5ii":
            return self.output_mode_id in ("all", "line_all", "line_single", "line_balanced")
        if self.device_family == "e50ii":
            return True
        if self.device_family == "d900":
            return True
        if self.device_family == "dx9d":
            return self.output_mode_id in ("all", "line_all", "pre_all", "line_rca", "line_xlr", "pre_rca", "pre_xlr")
        return False

    @property
    def has_opt_output(self) -> bool:
        if not self.is_dx1ii:
            return False
        return has_opt_output(self.output_mask)

    @property
    def is_volume_fixed(self) -> bool:
        """当前输出通路是否处于不可调音量的 0 dB / 纯 DAC 固定模式。"""
        if self.is_dx1ii:
            return self.fixed_0db
        if self.device_family == "dx5ii":
            return self.line_mode == "dac" and self.output_mode_id in DX5II_LINE_OUTPUT_IDS
        if self.device_family == "e50ii":
            return self.line_mode == "dac"
        if self.device_family == "dx9d":
            return self.line_mode == "dac" and self.output_mode_id in DX9D_LINE_OUTPUT_IDS
        if self.device_family == "d900":
            return self.output_mode_id == "dac"
        return False

    @property
    def active_analog_channel(self) -> str:
        bits = self.output_mask & (OutputBit.LO | OutputBit.HP)
        if bits == OutputBit.HP:
            return "hp"
        if bits == OutputBit.LO:
            return "lo"
        return "loHp"

    @property
    def active_analog_volume(self) -> int:
        ch = self.active_analog_channel
        if ch == "hp":
            return self.hp_volume
        if ch == "lo":
            return self.lo_volume
        return self.lo_hp_volume

    @property
    def effective_control_target(self) -> Optional[str]:
        if not self.is_dx1ii:
            return None if self.is_volume_fixed else "analog"
        if self.fixed_0db:
            return None
        analog = self.has_analog_output
        opt = self.has_opt_output
        if self.volume_linked and analog and opt:
            return self.control_target
        if self.control_target == "analog" and analog:
            return "analog"
        if self.control_target == "opt" and opt:
            return "opt"
        if analog:
            return "analog"
        if opt:
            return "opt"
        return None

    @property
    def display_volume_target(self) -> Optional[str]:
        target = self.effective_control_target
        if not self.is_dx1ii:
            return target
        if self.fixed_0db or not self.volume_linked or not (self.has_analog_output and self.has_opt_output):
            return target
        analog_vol = self.active_analog_volume
        if analog_vol == self.opt_volume:
            return target
        return "analog" if analog_vol > self.opt_volume else "opt"

    @property
    def main_volume_raw(self) -> int:
        if not self.is_dx1ii:
            return VOLUME_RAW_MAX if self.is_volume_fixed else max(0, min(990, int(round((self.volume_db + 99.0) * 10.0))))
        if self.fixed_0db:
            return VOLUME_RAW_MAX
        if self.display_volume_target == "opt":
            return self.opt_volume
        return self.active_analog_volume

    @property
    def main_volume_db(self) -> float:
        if not self.is_dx1ii:
            return 0.0 if self.is_volume_fixed else float(self.volume_db)
        return volume_raw_to_db(self.main_volume_raw)

    @property
    def main_volume_text(self) -> str:
        if self.is_volume_fixed:
            return "0.0 dB FIXED"
        if not self.is_dx1ii:
            return format_db_value(self.volume_db)
        return format_volume_db(self.main_volume_raw)

    @property
    def main_muted(self) -> bool:
        if not self.is_dx1ii:
            return self.analog_muted
        analog = self.has_analog_output
        opt = self.has_opt_output
        if self.fixed_0db:
            return (not analog or self.analog_muted) and (not opt or self.opt_muted)
        if self.volume_linked and analog and opt:
            return self.analog_muted or self.opt_muted
        if self.effective_control_target == "opt":
            return self.opt_muted
        return self.analog_muted

    @property
    def can_link_volume(self) -> bool:
        return self.is_dx1ii and not self.fixed_0db and self.has_analog_output and self.has_opt_output

    @property
    def can_switch_control_target(self) -> bool:
        return self.can_link_volume and not self.volume_linked

    @property
    def is_device_busy(self) -> bool:
        return self.device_ui_state not in ("working", "standby", "screenOff")

    @property
    def is_ui_locked(self) -> bool:
        return not self.connected or self.standby or self.is_device_busy

    @property
    def sample_rate_text(self) -> str:
        return format_sample_rate(self.sample_rate, self.sample_format)

    @property
    def output_summary(self) -> str:
        return format_output_label(self.device_family, self.output_mask, self.output_mode_id)
