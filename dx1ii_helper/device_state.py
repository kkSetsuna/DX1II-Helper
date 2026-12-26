"""Topping DX1 II 不可变设备状态快照模型。

所有状态对象均使用 `@dataclass(frozen=True)`，可安全跨线程传递给 PySide6 UI 渲染层。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple, Union

from .protocol import (
    DEFAULT_ANALOG_VOLUME_RAW,
    OutputBit,
    VOLUME_RAW_MAX,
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
    """3 通道实时 VU 表状态快照（L / R / MIC）。"""

    supported: bool = False
    subscribed: bool = False
    source: str = "analog"  # "analog" | "opt"
    left: VuChannelState = VuChannelState()
    right: VuChannelState = VuChannelState()
    mic: VuChannelState = VuChannelState()
    meter_epoch: int = 0

    @property
    def channels(self) -> Tuple[VuChannelState, VuChannelState, VuChannelState]:
        return (self.left, self.right, self.mic)


@dataclass(frozen=True)
class FixedRestoreSnapshot:
    """退出 0dB 固定输出模式时用于恢复的快照。"""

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
    """Topping DX1 II 完整不可变状态快照。"""

    # 连接与协议状态
    connected: bool = False
    sync_status: str = "disconnected"  # "disconnected" | "syncing" | "ready" | "incomplete"
    protocol_mode: str = "next"        # "next" | "legacy"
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
    input_source: str = "usb"  # "usb" | "opt"
    output_mask: int = int(OutputBit.HP)
    fixed_output_mask: int = int(OutputBit.LO | OutputBit.OPT)
    fixed_0db: bool = False
    fixed_restore_snapshot: Optional[FixedRestoreSnapshot] = None

    # 四路音量、控制目标与静音
    hp_volume: int = DEFAULT_ANALOG_VOLUME_RAW
    lo_volume: int = DEFAULT_ANALOG_VOLUME_RAW
    lo_hp_volume: int = DEFAULT_ANALOG_VOLUME_RAW
    opt_volume: int = VOLUME_RAW_MAX
    control_target: str = "analog"  # "analog" | "opt"
    volume_linked: bool = False
    analog_muted: bool = False
    opt_muted: bool = False

    # 增益与 PEQ
    high_gain: bool = False
    peq_route: str = "analog"  # "analog" | "opt" | "both"
    eq_index: int = 0          # 0=OFF, 1=EQ1, 2=EQ2, 3=EQ3
    peq_names: Tuple[str, str, str] = ("EQ1", "EQ2", "EQ3")
    peq_loaded: bool = False

    # 滤波器、声道平衡与光纤模式
    pcm_filter: int = 4         # 0..7 (F-1..F-8)
    analog_balance: int = 0     # -19..+19
    opt_balance: int = 0        # -19..+19
    opt_input_mode: int = 0     # 0=OPT d-1, 1=OPT d-2

    # 显示与电源设置
    brightness: int = 2                       # 1=低, 2=中, 3=高
    auto_screen_off: Union[int, str] = 10     # 5 | 10 | 30 | 60 | "off"
    display_mode: str = "volume"              # "volume" | "sampleRate"
    auto_standby: Union[int, str] = 5         # 1 | 5 | 10 | "off"

    # 遥控器与旋钮按键
    remote_enabled: bool = True
    remote_arrow_action: str = "input"        # "input" | "mediaTrack"
    remote_mute_action: str = "mute"          # "mute" | "mediaPlayPause" | "adaptive"
    knob_single_action: str = "input"
    knob_double_action: str = "output"
    knob_event_capabilities: int = 3          # bit0=single, bit1=double

    # 旋钮循环范围掩码
    output_cycle_mask: int = 112              # 1..127
    fixed_output_cycle_mask: int = 7          # 1..7
    peq_route_cycle_mask: int = 7             # 1..7
    filter_cycle_mask: int = 255              # 1..255
    eq_cycle_mask: int = 15                   # 1..15
    scene_cycle_mask: int = 7                 # 1..7

    # 场景 C1-C3
    current_scene: Optional[int] = None       # 0=C1, 1=C2, 2=C3 | None

    # Legacy 兼容字段
    legacy_lineout_mode: int = 0
    legacy_eq_follow: bool = False
    legacy_volume_follow: bool = False

    # 硬件麦克风与实时 VU
    mic: MicState = MicState()
    vu: VuSnapshot = VuSnapshot()

    # ------------------------------------------------------------------
    # 便捷派生属性（对齐官方 mod_20351.js 状态选择器）
    # ------------------------------------------------------------------

    @property
    def has_analog_output(self) -> bool:
        return has_analog_output(self.output_mask)

    @property
    def has_hp_output(self) -> bool:
        return bool(self.output_mask & OutputBit.HP)

    @property
    def has_lo_output(self) -> bool:
        return bool(self.output_mask & OutputBit.LO)

    @property
    def has_opt_output(self) -> bool:
        return has_opt_output(self.output_mask)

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
        if self.fixed_0db or not self.volume_linked or not (self.has_analog_output and self.has_opt_output):
            return target
        analog_vol = self.active_analog_volume
        if analog_vol == self.opt_volume:
            return target
        return "analog" if analog_vol > self.opt_volume else "opt"

    @property
    def main_volume_raw(self) -> int:
        if self.fixed_0db:
            return VOLUME_RAW_MAX
        if self.display_volume_target == "opt":
            return self.opt_volume
        return self.active_analog_volume

    @property
    def main_volume_db(self) -> float:
        return volume_raw_to_db(self.main_volume_raw)

    @property
    def main_volume_text(self) -> str:
        if self.fixed_0db:
            return "0.0 dB FIXED"
        return format_volume_db(self.main_volume_raw)

    @property
    def main_muted(self) -> bool:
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
        return not self.fixed_0db and self.has_analog_output and self.has_opt_output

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
        parts = []
        if self.has_hp_output:
            parts.append("HP")
        if self.has_lo_output:
            parts.append("LO")
        if self.has_opt_output:
            parts.append("OPT")
        return "+".join(parts) if parts else "NONE"
