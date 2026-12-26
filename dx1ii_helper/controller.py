"""Topping DX1 II 设备控制器（纯 Python，零 PySide6 依赖）。

负责协调底层 HID 传输层、协议拼包/解析、握手同步、低频心跳、滑块节流写入与
1200ms 回显保护窗口、按需 VU 订阅以及向 UI 层广播不可变状态快照。
"""

from __future__ import annotations

from dataclasses import replace
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Protocol, Set, Tuple, Union

from .device_state import (
    DeviceState,
    FixedRestoreSnapshot,
    MicState,
    VuChannelState,
    VuSnapshot,
)
from .hid_transport import HidDeviceInfo, WinHidTransport
from .protocol import (
    AUTO_SCREEN_OFF_VALUES,
    AUTO_STANDBY_TO_RAW,
    CYCLE_GROUP_ALIASES,
    CYCLE_MAX_MASKS,
    Cmd,
    CycleRangeAssembler,
    CycleRangeData,
    HidFrame,
    KNOB_ACTION_TO_CODE,
    MicStateAssembler,
    MicStateData,
    OutputBit,
    OutputStateAssembler,
    OutputStateData,
    PEQ_ROUTE_TO_CODE,
    PeqConfigInfo,
    PeqUploadAssembler,
    ProtocolType,
    REMOTE_ARROW_TO_RAW,
    REMOTE_MUTE_TO_RAW,
    VOLUME_RAW_MAX,
    VOLUME_RAW_MIN,
    VuFrame,
    build_cycle_write_report,
    build_output_write_report,
    decode_auto_screen_off,
    decode_auto_standby,
    decode_balance,
    decode_bcd_version,
    decode_device_ui_state,
    decode_eq_enable_state,
    decode_frame,
    decode_knob_action,
    decode_sampling,
    decode_uac_versions,
    decode_web_feature_flag,
    encode_auto_screen_off,
    encode_auto_standby,
    encode_balance,
    encode_hid_report,
    encode_knob_action,
    encode_mute_word,
    encode_output_state_word,
    feature_flag_to_mode,
    has_analog_output,
    has_opt_output,
    is_valid_output_mask,
    is_vu_capabilities_supported,
    normalize_volume_raw,
    sample_rate_to_vu_format,
    step_volume_raw,
    volume_raw_to_db,
)


StateListener = Callable[[DeviceState], None]
VuListener = Callable[[VuSnapshot], None]
ToastListener = Callable[[str, str], None]

_SYNC_REQUIRED_KEYS = frozenset({
    "output",
    "cycle",
    "state",
    "input",
    "filter",
    "gain",
    "brightness",
    "eq",
})

_SCENE_TRACKED_FIELDS = (
    "input_source",
    "opt_input_mode",
    "fixed_0db",
    "output_mask",
    "hp_volume",
    "lo_volume",
    "lo_hp_volume",
    "opt_volume",
    "volume_linked",
    "control_target",
    "high_gain",
    "pcm_filter",
    "eq_index",
    "peq_route",
    "analog_balance",
    "opt_balance",
)

_CYCLE_STATE_ATTR = {
    "output": "output_cycle_mask",
    "fixed_output": "fixed_output_cycle_mask",
    "peq_route": "peq_route_cycle_mask",
    "filter": "filter_cycle_mask",
    "eq": "eq_cycle_mask",
    "scene": "scene_cycle_mask",
}


class HidTransportLike(Protocol):
    """传输层抽象接口（便于单测注入 Mock Transport）。"""

    @property
    def is_connected(self) -> bool: ...

    @property
    def device_info(self) -> Optional[HidDeviceInfo]: ...

    def set_callbacks(
        self,
        on_report: Optional[Callable[[bytes], None]] = None,
        on_connect: Optional[Callable[[HidDeviceInfo], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
    ) -> None: ...

    def start(self) -> None: ...

    def close(self) -> None: ...

    def reconnect(self) -> None: ...

    def send(self, report: bytes) -> bool: ...


class Dx1iiController:
    """Topping DX1 II 统一设备控制器。"""

    VOLUME_THROTTLE_SEC = 0.070    # 70ms 音量拖拽节流
    MIC_THROTTLE_SEC = 0.060       # 60ms 麦克风拖拽节流
    ECHO_GUARD_SEC = 1.200         # 1200ms 回显保护窗口
    HEARTBEAT_INTERVAL_SEC = 2.0   # 低频心跳
    MIC_POLL_INTERVAL_SEC = 2.0    # 麦克风同步轮询
    VU_KEEPALIVE_SEC = 1.0         # VU 订阅保活间隔
    VU_EXPIRE_SEC = 0.5            # VU 信号过期归零阈值
    VU_OVERLOAD_HOLD_SEC = 1.0     # 削波红点保持时长

    def __init__(
        self,
        transport: Optional[HidTransportLike] = None,
        *,
        auto_start: bool = False,
        handshake_delay: float = 0.12,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._clock = clock
        self._handshake_delay = max(0.0, float(handshake_delay))
        self._transport: HidTransportLike = transport if transport is not None else WinHidTransport()
        self._transport.set_callbacks(
            on_report=self._on_report,
            on_connect=self._on_transport_connect,
            on_disconnect=self._on_transport_disconnect,
        )

        self._lock = threading.RLock()
        self._state = DeviceState()
        self._started = False
        self._stop_event = threading.Event()
        self._tick_thread: Optional[threading.Thread] = None
        self._session_epoch = 0

        # 监听器集合
        self._state_listeners: List[StateListener] = []
        self._vu_listeners: List[VuListener] = []
        self._toast_listeners: List[ToastListener] = []

        # 协议拼包器
        self._output_asm = OutputStateAssembler()
        self._cycle_asm = CycleRangeAssembler()
        self._mic_asm = MicStateAssembler(clock=clock)
        self._peq_asm = PeqUploadAssembler()

        # 握手与同步追踪
        self._synced_keys: Set[str] = set()
        self._connected_at: float = 0.0
        self._handshake_stage: int = 0
        self._peq_fallback_sent: bool = False
        self._last_heartbeat_at: float = 0.0

        # EQ 拆分状态缓存（0x1204 + 0x1206）
        self._eq_enabled_cache: Optional[bool] = None
        self._eq_slot_cache: Optional[int] = None

        # Next / Legacy 共用命令原始值缓存（处理 0x8107 晚于其他帧到达时的重解释）
        self._raw_auto_standby: Optional[int] = None
        self._raw_brightness: Optional[int] = None
        self._raw_auto_screen_off: Optional[int] = None

        # 场景调用保护窗口
        self._scene_recall_slot: Optional[int] = None
        self._scene_recall_until: float = 0.0

        # 音量节流与 1200ms 回显保护
        self._vol_pending_fields: Set[str] = set()
        self._vol_pending_mute: bool = False
        self._vol_pending_legacy_target: Optional[int] = None
        self._vol_last_sent_at: float = 0.0
        self._vol_guard_until: float = 0.0
        self._vol_guard_fields: Set[str] = set()
        self._vol_guard_analog_mute: bool = False
        self._vol_guard_opt_mute: bool = False
        self._vol_guard_target_values: Dict[str, Any] = {}

        # 延迟校准读取 outputState
        self._output_refresh_at: float = 0.0

        # 麦克风节流与回显保护
        self._mic_last_seq: Optional[int] = None
        self._mic_received_at: float = 0.0
        self._mic_attempts: int = 0
        self._mic_last_poll_at: float = 0.0
        self._mic_pending_volume: Optional[int] = None
        self._mic_pending_mute: Optional[bool] = None
        self._mic_last_sent_at: float = 0.0
        self._mic_guard_until: float = 0.0
        self._mic_guard_volume: Optional[int] = None
        self._mic_guard_muted: Optional[bool] = None

        # 按需实时 VU 订阅状态
        self._vu_wanted: bool = False
        self._vu_attempts: int = 0
        self._vu_last_tick_at: float = 0.0
        self._vu_prev_seq: Optional[int] = None
        self._vu_prev_context: Optional[int] = None
        self._vu_prev_sig: Optional[Tuple[str, int, int]] = None
        self._vu_last_frame_at: float = 0.0
        self._vu_invalidate_until: float = 0.0
        self._vu_invalidate_fmt: Optional[int] = None
        self._vu_invalidate_src: Optional[str] = None

        if auto_start:
            self.start()

    # ------------------------------------------------------------------
    # 状态访问与监听器注册
    # ------------------------------------------------------------------

    @property
    def state(self) -> DeviceState:
        with self._lock:
            return self._state

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._state.connected

    def add_state_listener(self, cb: StateListener) -> Callable[[], None]:
        with self._lock:
            if cb not in self._state_listeners:
                self._state_listeners.append(cb)
        return lambda: self.remove_state_listener(cb)

    def remove_state_listener(self, cb: StateListener) -> None:
        with self._lock:
            if cb in self._state_listeners:
                self._state_listeners.remove(cb)

    def add_vu_listener(self, cb: VuListener) -> Callable[[], None]:
        with self._lock:
            if cb not in self._vu_listeners:
                self._vu_listeners.append(cb)
        return lambda: self.remove_vu_listener(cb)

    def remove_vu_listener(self, cb: VuListener) -> None:
        with self._lock:
            if cb in self._vu_listeners:
                self._vu_listeners.remove(cb)

    def add_toast_listener(self, cb: ToastListener) -> Callable[[], None]:
        with self._lock:
            if cb not in self._toast_listeners:
                self._toast_listeners.append(cb)
        return lambda: self.remove_toast_listener(cb)

    def remove_toast_listener(self, cb: ToastListener) -> None:
        with self._lock:
            if cb in self._toast_listeners:
                self._toast_listeners.remove(cb)

    def _emit_state(self, snapshot: DeviceState) -> None:
        with self._lock:
            listeners = list(self._state_listeners)
        for cb in listeners:
            try:
                cb(snapshot)
            except Exception:
                pass

    def _emit_vu(self, vu: VuSnapshot) -> None:
        with self._lock:
            listeners = list(self._vu_listeners)
        for cb in listeners:
            try:
                cb(vu)
            except Exception:
                pass

    def _emit_toast(self, message: str, level: str = "info") -> None:
        with self._lock:
            listeners = list(self._toast_listeners)
        for cb in listeners:
            try:
                cb(message, level)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # 生命周期与连接管理
    # ------------------------------------------------------------------

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop_event.clear()

        self._tick_thread = threading.Thread(
            target=self._periodic_loop, name="dx1ii-controller-tick", daemon=True
        )
        self._tick_thread.start()
        self._transport.start()

    def close(self) -> None:
        with self._lock:
            was_started = self._started
            self._started = False
            self._stop_event.set()
            should_unsub = self._state.connected and (self._vu_wanted or self._state.vu.subscribed)
            self._vu_wanted = False

        if should_unsub:
            self._send_cmd(Cmd.VU_SUBSCRIPTION, 0, ProtocolType.WRITE_NACK, include_crc=True)

        self._transport.close()

        tick = self._tick_thread
        if tick and tick.is_alive() and tick is not threading.current_thread():
            tick.join(timeout=2.0)
        self._tick_thread = None

        if was_started:
            with self._lock:
                self._state = DeviceState(connected=False, sync_status="disconnected")

    def reconnect(self) -> None:
        """触发底层 HID 立即重连。"""
        self._transport.reconnect()

    def refresh_state(self) -> None:
        """主动重新发送全套只读状态查询（不修改任何设备配置）。"""
        with self._lock:
            if not self._state.connected:
                return
        self._send_readonly_queries()
        self._send_cmd(Cmd.UPLOAD, 0, ProtocolType.READ_NACK)

    def set_vu_wanted(self, wanted: bool) -> None:
        """控制是否订阅 3 通道实时 VU 电平帧（窗口打开 True，隐藏到托盘 False）。"""
        want = bool(wanted)
        vu_to_emit: Optional[VuSnapshot] = None
        state_to_emit: Optional[DeviceState] = None
        cmd_to_send: Optional[int] = None

        with self._lock:
            if self._vu_wanted == want:
                return
            self._vu_wanted = want
            connected = self._state.connected
            vu_supported = self._state.vu.supported
            active_for_vu = connected and not self._state.standby and not self._state.is_device_busy

            if want:
                if active_for_vu:
                    if vu_supported:
                        cmd_to_send = 1
                        self._vu_last_tick_at = self._clock()
                    else:
                        # 再探一次能力
                        self._vu_attempts = 0
            else:
                if connected and (self._state.vu.subscribed or vu_supported):
                    cmd_to_send = 0
                new_vu = self._cleared_vu_locked(subscribed=False)
                if new_vu != self._state.vu:
                    self._state = replace(self._state, vu=new_vu)
                    vu_to_emit = new_vu
                    state_to_emit = self._state

        if cmd_to_send == 1:
            self._send_cmd(Cmd.VU_SUBSCRIPTION, 1, ProtocolType.WRITE_NACK, include_crc=True)
            self._send_cmd(Cmd.VU_STATUS, 0, ProtocolType.READ_NACK, include_crc=True)
        elif cmd_to_send == 0:
            self._send_cmd(Cmd.VU_SUBSCRIPTION, 0, ProtocolType.WRITE_NACK, include_crc=True)
        elif want and self.is_connected and not self.state.vu.supported:
            self._send_cmd(Cmd.VU_CAPABILITIES, 0, ProtocolType.READ_NACK, include_crc=True)

        if vu_to_emit is not None:
            self._emit_vu(vu_to_emit)
        if state_to_emit is not None:
            self._emit_state(state_to_emit)

    # ------------------------------------------------------------------
    # 底层传输回调与握手同步
    # ------------------------------------------------------------------

    def _reset_session_caches_locked(self) -> None:
        self._output_asm.reset()
        self._cycle_asm.reset()
        self._mic_asm.reset()
        self._peq_asm.reset()
        self._synced_keys.clear()
        self._handshake_stage = 0
        self._peq_fallback_sent = False
        self._eq_enabled_cache = None
        self._eq_slot_cache = None
        self._raw_auto_standby = None
        self._raw_brightness = None
        self._raw_auto_screen_off = None
        self._scene_recall_slot = None
        self._scene_recall_until = 0.0
        self._vol_pending_fields.clear()
        self._vol_pending_mute = False
        self._vol_pending_legacy_target = None
        self._vol_guard_until = 0.0
        self._vol_guard_fields.clear()
        self._vol_guard_analog_mute = False
        self._vol_guard_opt_mute = False
        self._vol_guard_target_values.clear()
        self._output_refresh_at = 0.0
        self._mic_last_seq = None
        self._mic_received_at = 0.0
        self._mic_attempts = 0
        self._mic_last_poll_at = 0.0
        self._mic_pending_volume = None
        self._mic_pending_mute = None
        self._mic_guard_until = 0.0
        self._mic_guard_volume = None
        self._mic_guard_muted = None
        self._vu_attempts = 0
        self._vu_last_tick_at = 0.0
        self._vu_prev_seq = None
        self._vu_prev_context = None
        self._vu_prev_sig = None
        self._vu_last_frame_at = 0.0
        self._vu_invalidate_until = 0.0

    def _on_transport_connect(self, info: HidDeviceInfo) -> None:
        now = self._clock()
        with self._lock:
            self._session_epoch += 1
            self._reset_session_caches_locked()
            self._connected_at = now
            self._last_heartbeat_at = now
            self._handshake_stage = 1
            self._state = DeviceState(
                connected=True,
                sync_status="syncing",
                protocol_mode="next",
                model_name=info.product_name or "DX1 II",
                serial_number=info.serial_number,
            )
            snap = self._state

        self._emit_state(snap)
        # 第一步握手：发送 connectState=1（设备会自动全量推送当前状态和 3 组 PEQ 配置）
        self._send_cmd(Cmd.CONNECT_STATE, 1, ProtocolType.WRITE_NACK)
        if self._handshake_delay <= 0.0:
            self._run_handshake_stage2()

    def _run_handshake_stage2(self) -> None:
        with self._lock:
            if not self._state.connected or self._handshake_stage >= 2:
                return
            self._handshake_stage = 2
            self._mic_attempts = 1
            self._vu_attempts = 1
            self._mic_last_poll_at = self._clock()
        self._send_readonly_queries()

    def _send_readonly_queries(self) -> None:
        """发送全套只读查询命令，补全设备元数据、循环范围、旋钮、麦克风与 VU 能力。"""
        queries = (
            (Cmd.HARDWARE_VERSION, False),
            (Cmd.SOFTWARE_VERSION, False),
            (Cmd.UAC_VERSIONS, False),
            (Cmd.WEB_FEATURE_FLAG, False),
            (Cmd.OPT_ACTIVE, False),
            (Cmd.USB_ACTIVE, False),
            (Cmd.STATE, False),
            (Cmd.OUTPUT_STATE, False),
            (Cmd.CYCLE_RANGE, False),
            (Cmd.REMOTE_ARROW, False),
            (Cmd.REMOTE_MUTE, False),
            (Cmd.KNOB_SINGLE, False),
            (Cmd.KNOB_DOUBLE, False),
            (Cmd.KNOB_EVENT, False),
            (Cmd.EQ_ENABLE_STATE, False),
            (Cmd.EQ_CURRENT_CONFIG, False),
            (Cmd.MIC_STATE, True),
            (Cmd.VU_CAPABILITIES, True),
        )
        for cmd, use_crc in queries:
            self._send_cmd(cmd, 0, ProtocolType.READ_NACK, include_crc=use_crc)

    def _on_transport_disconnect(self, reason: str) -> None:
        with self._lock:
            self._session_epoch += 1
            was_connected = self._state.connected
            self._reset_session_caches_locked()
            self._state = DeviceState(
                connected=False,
                sync_status="disconnected",
                model_name=self._state.model_name,
                last_error=None if reason == "manual_reconnect" else reason,
            )
            snap = self._state
            vu = snap.vu

        if was_connected:
            self._emit_vu(vu)
            self._emit_state(snap)

    # ------------------------------------------------------------------
    # 周期后台任务（心跳、节流刷新、VU 保活/衰减、握手阶段 2）
    # ------------------------------------------------------------------

    def _periodic_loop(self) -> None:
        while not self._stop_event.wait(timeout=0.05):
            try:
                self._tick_once()
            except Exception:
                pass

    def _tick_once(self) -> None:
        now = self._clock()
        do_handshake_stage2 = False
        do_peq_fallback = False
        do_heartbeat = False
        do_output_refresh = False
        do_vu_cap = False
        do_vu_sub = False
        do_vu_status = False
        do_mic_poll = False
        vol_reports: List[bytes] = []
        mic_reports: List[bytes] = []
        state_to_emit: Optional[DeviceState] = None
        vu_to_emit: Optional[VuSnapshot] = None

        with self._lock:
            if not self._state.connected:
                return

            # 1) 握手阶段 2 延迟发送只读查询
            if self._handshake_stage == 1 and (now - self._connected_at) >= self._handshake_delay:
                self._handshake_stage = 2
                self._mic_attempts = 1
                self._vu_attempts = 1
                self._mic_last_poll_at = now
                do_handshake_stage2 = True

            # 2) PEQ 配置上传兜底（1.5s 内未收到 connectState 自动推送则主动读 0x1106）
            if (
                not self._state.peq_loaded
                and not self._peq_fallback_sent
                and (now - self._connected_at) >= 1.5
            ):
                self._peq_fallback_sent = True
                do_peq_fallback = True

            # 3) 同步超时收敛：3.5s 后若收到部分核心状态仍标记为 ready，避免 UI 永久 syncing
            if self._state.sync_status == "syncing" and (now - self._connected_at) >= 3.5:
                new_status = "ready" if self._synced_keys else "incomplete"
                self._state = replace(self._state, sync_status=new_status)
                state_to_emit = self._state

            # 4) 刷新节流音量写队列（~70ms）
            if (self._vol_pending_fields or self._vol_pending_mute or self._vol_pending_legacy_target is not None):
                if (now - self._vol_last_sent_at) >= self.VOLUME_THROTTLE_SEC:
                    vol_reports = self._collect_pending_volume_reports_locked(now)

            # 5) 刷新节流麦克风写队列（~60ms）
            if self._mic_pending_volume is not None or self._mic_pending_mute is not None:
                if (now - self._mic_last_sent_at) >= self.MIC_THROTTLE_SEC:
                    mic_reports = self._collect_pending_mic_reports_locked(now)

            # 6) 延迟读取 0x810A 校准快照
            if self._output_refresh_at > 0 and now >= self._output_refresh_at:
                if (
                    not self._vol_pending_fields
                    and not self._vol_pending_mute
                    and now > self._vol_guard_until
                    and self._state.protocol_mode == "next"
                ):
                    self._output_refresh_at = 0.0
                    do_output_refresh = True
                else:
                    self._output_refresh_at = now + 0.2

            # 7) 低频心跳（每 2s）
            if (now - self._last_heartbeat_at) >= self.HEARTBEAT_INTERVAL_SEC:
                self._last_heartbeat_at = now
                do_heartbeat = True

            # 8) 活跃态下的 VU 保活与麦克风同步轮询
            active_audio = not self._state.standby and not self._state.is_device_busy
            if active_audio:
                if (now - self._vu_last_tick_at) >= self.VU_KEEPALIVE_SEC:
                    self._vu_last_tick_at = now
                    if self._state.vu.supported:
                        if self._vu_wanted:
                            do_vu_sub = True
                            do_vu_status = True
                    elif self._vu_attempts < 3:
                        self._vu_attempts += 1
                        do_vu_cap = True

                mic_interval = 1.0 if self._state.mic.mode == "probing" else self.MIC_POLL_INTERVAL_SEC
                if (
                    self._mic_pending_volume is None
                    and self._mic_pending_mute is None
                    and (now - self._mic_last_poll_at) >= mic_interval
                ):
                    if self._state.mic.mode == "device":
                        self._mic_last_poll_at = now
                        do_mic_poll = True
                    elif self._state.mic.mode == "probing":
                        if self._mic_attempts < 3:
                            self._mic_attempts += 1
                            self._mic_last_poll_at = now
                            do_mic_poll = True
                        else:
                            new_mode = "legacy" if self._state.protocol_mode == "legacy" else "unavailable"
                            self._state = replace(
                                self._state,
                                mic=replace(self._state.mic, mode=new_mode, supported=False),
                            )
                            state_to_emit = self._state

            # 9) VU 帧 500ms 过期归零 & 削波红点 1s 过期
            expired_vu = self._expire_vu_locked(now)
            if expired_vu is not None:
                self._state = replace(self._state, vu=expired_vu)
                vu_to_emit = expired_vu

        # 在锁外发送 HID 报文与触发回调
        if do_handshake_stage2:
            self._send_readonly_queries()
        if do_peq_fallback:
            self._send_cmd(Cmd.UPLOAD, 0, ProtocolType.READ_NACK)
        for rep in vol_reports:
            self._transport.send(rep)
        for rep in mic_reports:
            self._transport.send(rep)
        if do_output_refresh:
            self._send_cmd(Cmd.OUTPUT_STATE, 0, ProtocolType.READ_NACK)
        if do_heartbeat:
            self._send_cmd(Cmd.HEARTBEAT, 1, ProtocolType.WRITE_NACK)
        if do_vu_cap:
            self._send_cmd(Cmd.VU_CAPABILITIES, 0, ProtocolType.READ_NACK, include_crc=True)
        if do_vu_sub:
            self._send_cmd(Cmd.VU_SUBSCRIPTION, 1, ProtocolType.WRITE_NACK, include_crc=True)
        if do_vu_status:
            self._send_cmd(Cmd.VU_STATUS, 0, ProtocolType.READ_NACK, include_crc=True)
        if do_mic_poll:
            self._send_cmd(Cmd.MIC_STATE, 0, ProtocolType.READ_NACK, include_crc=True)

        if vu_to_emit is not None:
            self._emit_vu(vu_to_emit)
        if state_to_emit is not None:
            self._emit_state(state_to_emit)

    # ------------------------------------------------------------------
    # 入站报文解码与状态更新
    # ------------------------------------------------------------------

    def _on_report(self, raw: bytes) -> None:
        decoded = decode_frame(raw)
        if decoded is None:
            return
        if isinstance(decoded, VuFrame):
            self._handle_vu_frame(decoded)
        else:
            self._handle_hid_frame(decoded)

    def _handle_vu_frame(self, frame: VuFrame) -> None:
        now = self._clock()
        vu_to_emit: Optional[VuSnapshot] = None
        state_to_emit: Optional[DeviceState] = None

        with self._lock:
            if not self._state.connected or not self._vu_wanted or not self._state.vu.supported:
                return
            if not frame.subscribed:
                if self._state.vu.subscribed:
                    cleared = self._cleared_vu_locked(subscribed=False)
                    self._state = replace(self._state, vu=cleared)
                    vu_to_emit = cleared
                    state_to_emit = self._state
            else:
                # 切换采样率或输出目标后的瞬态过滤窗口（500ms）
                if now < self._vu_invalidate_until:
                    if self._vu_invalidate_fmt is not None and frame.playback_format != self._vu_invalidate_fmt:
                        return
                    if self._vu_invalidate_src is not None and frame.source != self._vu_invalidate_src:
                        return

                if self._vu_last_frame_at > 0 and (now - self._vu_last_frame_at) >= self.VU_EXPIRE_SEC:
                    self._vu_prev_seq = None

                if self._vu_prev_seq is not None:
                    diff = (frame.sequence - self._vu_prev_seq) & 0xFF
                    if diff == 0 or diff >= 128:
                        return

                sig = (frame.source, frame.playback_format, frame.mic_format)
                sig_changed = self._vu_prev_sig is not None and self._vu_prev_sig != sig
                ctx_changed = sig_changed or (
                    self._vu_prev_context is not None and self._vu_prev_context != frame.context
                )
                was_subscribed = self._state.vu.subscribed

                self._vu_prev_seq = frame.sequence
                self._vu_prev_context = frame.context
                self._vu_prev_sig = sig
                self._vu_last_frame_at = now
                self._vu_invalidate_until = 0.0

                old_channels = self._state.vu.channels
                new_channels: List[VuChannelState] = []
                for idx, ch in enumerate(frame.channels):
                    if idx == 2 and self._state.mic.opt_input_blocked:
                        new_channels.append(VuChannelState())
                        continue
                    prev_ov = old_channels[idx].overload_until
                    if ch.state != 1:
                        ov_until = 0.0
                    elif ch.overload:
                        ov_until = now + self.VU_OVERLOAD_HOLD_SEC
                    elif ctx_changed:
                        ov_until = 0.0
                    else:
                        ov_until = prev_ov if prev_ov > now else 0.0
                    new_channels.append(
                        VuChannelState(
                            state=ch.state,
                            height=ch.height if ch.state == 1 else 0.0,
                            db=ch.db if ch.state == 1 else -60.0,
                            muted=ch.muted,
                            overload=ov_until > now,
                            overload_until=ov_until,
                            received_at=now if ch.state == 1 else 0.0,
                        )
                    )

                new_vu = VuSnapshot(
                    supported=True,
                    subscribed=True,
                    source=frame.source,
                    left=new_channels[0],
                    right=new_channels[1],
                    mic=new_channels[2],
                    meter_epoch=self._state.vu.meter_epoch + (1 if sig_changed else 0),
                )
                self._state = replace(self._state, vu=new_vu)
                vu_to_emit = new_vu
                if not was_subscribed:
                    state_to_emit = self._state

        if vu_to_emit is not None:
            self._emit_vu(vu_to_emit)
        if state_to_emit is not None:
            self._emit_state(state_to_emit)

    def _handle_hid_frame(self, frame: HidFrame) -> None:
        now = self._clock()
        state_changed = False
        vu_changed = False
        toast: Optional[Tuple[str, str]] = None
        follow_up_cmds: List[Tuple[int, int, int, bool]] = []

        with self._lock:
            if not self._state.connected:
                return
            st = self._state

            # 1) 0x810A: DX1 II Next 12 帧输出/音量/静音状态
            if frame.cmd == Cmd.OUTPUT_STATE and frame.total_frame_len == 12:
                snap_out, incr = self._output_asm.ingest(frame)
                if snap_out is not None:
                    new_st = self._apply_output_snapshot_locked(st, snap_out, now)
                    self._synced_keys.add("output")
                    new_st = self._maybe_mark_ready_locked(new_st)
                    if new_st != self._state:
                        self._state = new_st
                        state_changed = True
                elif incr is not None:
                    new_st = self._apply_output_incremental_locked(st, incr, now)
                    self._output_refresh_at = now + 0.2
                    if new_st != self._state:
                        self._state = new_st
                        state_changed = True

            # 2) 0x810D: DX1 II Next 7 帧循环范围
            elif frame.cmd == Cmd.CYCLE_RANGE and frame.total_frame_len == 7:
                cyc = self._cycle_asm.ingest(frame)
                if cyc is not None:
                    new_st = replace(
                        st,
                        output_cycle_mask=cyc.output,
                        fixed_output_cycle_mask=cyc.fixed_output,
                        peq_route_cycle_mask=cyc.peq_route,
                        filter_cycle_mask=cyc.filter,
                        eq_cycle_mask=cyc.eq,
                        scene_cycle_mask=cyc.scene,
                    )
                    self._synced_keys.add("cycle")
                    new_st = self._maybe_mark_ready_locked(new_st)
                    if new_st != self._state:
                        self._state = new_st
                        state_changed = True

            # 3) 0x8112: 4 帧硬件麦克风状态（需严格 CRC 校验）
            elif frame.cmd == Cmd.MIC_STATE:
                mic_data = self._mic_asm.ingest(frame)
                if mic_data is not None:
                    new_st = self._apply_mic_state_locked(st, mic_data, now)
                    if new_st != self._state:
                        self._state = new_st
                        state_changed = True

            # 4) 0x1106: 机内 3 组 PEQ 配置上传（解析真实预设名称）
            elif frame.cmd == Cmd.UPLOAD:
                configs = self._peq_asm.ingest(frame)
                if configs:
                    names = self._extract_peq_names(configs)
                    new_st = replace(st, peq_names=names, peq_loaded=True)
                    if new_st != self._state:
                        self._state = new_st
                        state_changed = True

            # 5) VU 控制帧（0x111E / 0x111F / 0x1120，需 CRC 校验 & proto=32）
            elif frame.cmd in (Cmd.VU_CAPABILITIES, Cmd.VU_SUBSCRIPTION, Cmd.VU_STATUS):
                if frame.crc_valid and frame.total_frame_len == 1 and frame.cur_frame == 1 and frame.protocol_type == ProtocolType.WRITE_NACK:
                    if frame.cmd == Cmd.VU_CAPABILITIES:
                        supported = is_vu_capabilities_supported(frame.data)
                        if supported != st.vu.supported:
                            new_vu = replace(st.vu, supported=supported) if supported else self._cleared_vu_locked(subscribed=False, supported=False)
                            self._state = replace(st, vu=new_vu)
                            state_changed = True
                            vu_changed = True
                        if supported and self._vu_wanted and not st.standby and not st.is_device_busy:
                            follow_up_cmds.append((Cmd.VU_SUBSCRIPTION, 1, ProtocolType.WRITE_NACK, True))
                            follow_up_cmds.append((Cmd.VU_STATUS, 0, ProtocolType.READ_NACK, True))
                    elif frame.cmd == Cmd.VU_SUBSCRIPTION:
                        sub_ok = (frame.data == 1) and self._vu_wanted and st.vu.supported
                        if sub_ok and not st.vu.subscribed:
                            self._vu_prev_seq = None
                            self._vu_last_frame_at = 0.0
                            new_vu = replace(st.vu, subscribed=True)
                            self._state = replace(st, vu=new_vu)
                            state_changed = True
                            vu_changed = True
                        elif not sub_ok and st.vu.subscribed:
                            new_vu = self._cleared_vu_locked(subscribed=False)
                            self._state = replace(st, vu=new_vu)
                            state_changed = True
                            vu_changed = True
                    elif frame.cmd == Cmd.VU_STATUS and ((frame.data >> 24) & 0xFF) == 2:
                        updated_vu = self._apply_vu_status_locked(st, frame.data)
                        if updated_vu is not None and updated_vu != st.vu:
                            self._state = replace(st, vu=updated_vu)
                            vu_changed = True

            # 6) 单帧命令
            elif frame.total_frame_len == 1 and frame.cur_frame == 1:
                new_st, toast, extra_cmds = self._apply_single_frame_locked(st, frame, now)
                follow_up_cmds.extend(extra_cmds)
                new_st = self._maybe_mark_ready_locked(new_st)
                if new_st != self._state:
                    self._state = new_st
                    state_changed = True

            snap = self._state
            vu_snap = snap.vu

        for cmd, data, proto, crc in follow_up_cmds:
            self._send_cmd(cmd, data, proto, include_crc=crc)

        if vu_changed:
            self._emit_vu(vu_snap)
        if state_changed:
            self._emit_state(snap)
        if toast is not None:
            self._emit_toast(toast[0], toast[1])

    def _apply_output_snapshot_locked(
        self, st: DeviceState, out: OutputStateData, now: float
    ) -> DeviceState:
        guard_active = now <= self._vol_guard_until
        hp_v = self._guard_pick("hp_volume", out.hp_volume, st.hp_volume, guard_active)
        lo_v = self._guard_pick("lo_volume", out.lo_volume, st.lo_volume, guard_active)
        lo_hp_v = self._guard_pick("lo_hp_volume", out.lo_hp_volume, st.lo_hp_volume, guard_active)
        opt_v = self._guard_pick("opt_volume", out.opt_volume, st.opt_volume, guard_active)

        analog_m = (
            st.analog_muted
            if (guard_active and self._vol_guard_analog_mute and out.analog_muted != self._vol_guard_target_values.get("analog_muted"))
            else out.analog_muted
        )
        opt_m = (
            st.opt_muted
            if (guard_active and self._vol_guard_opt_mute and out.opt_muted != self._vol_guard_target_values.get("opt_muted"))
            else out.opt_muted
        )

        restore_snap: Optional[FixedRestoreSnapshot] = None
        if out.fixed_restore_snapshot.valid:
            r = out.fixed_restore_snapshot
            restore_snap = FixedRestoreSnapshot(
                valid=True,
                output_mask=r.output_mask,
                volume_linked=r.volume_linked,
                control_target=r.control_target,
                analog_muted=r.analog_muted,
                opt_muted=r.opt_muted,
                hp_volume=r.hp_volume,
                lo_volume=r.lo_volume,
                lo_hp_volume=r.lo_hp_volume,
                opt_volume=r.opt_volume,
            )

        fixed_out_mask = out.output_mask if out.fixed_0db else st.fixed_output_mask

        # 若控制目标变化，设置 VU 瞬态失效窗口
        if out.control_target != st.control_target:
            self._invalidate_vu_locked(now, source=out.control_target)

        return self._apply_scene_tracking_locked(
            st,
            replace(
                st,
                output_mask=out.output_mask,
                fixed_output_mask=fixed_out_mask,
                fixed_0db=out.fixed_0db,
                volume_linked=out.volume_linked,
                control_target=out.control_target,
                peq_route=out.peq_route,
                hp_volume=hp_v,
                lo_volume=lo_v,
                lo_hp_volume=lo_hp_v,
                opt_volume=opt_v,
                analog_muted=analog_m,
                opt_muted=opt_m,
                fixed_restore_snapshot=restore_snap,
            ),
            now,
        )

    def _apply_output_incremental_locked(
        self, st: DeviceState, incr: Dict[str, Any], now: float
    ) -> DeviceState:
        guard_active = now <= self._vol_guard_until
        patch: Dict[str, Any] = {}
        for field in ("hp_volume", "lo_volume", "lo_hp_volume", "opt_volume"):
            if field in incr:
                patch[field] = self._guard_pick(field, incr[field], getattr(st, field), guard_active)
        if "analog_muted" in incr:
            val = incr["analog_muted"]
            if not (guard_active and self._vol_guard_analog_mute and val != self._vol_guard_target_values.get("analog_muted")):
                patch["analog_muted"] = val
        if "opt_muted" in incr:
            val = incr["opt_muted"]
            if not (guard_active and self._vol_guard_opt_mute and val != self._vol_guard_target_values.get("opt_muted")):
                patch["opt_muted"] = val
        if not patch:
            return st
        return self._apply_scene_tracking_locked(st, replace(st, **patch), now)

    def _guard_pick(self, field: str, incoming: int, current: int, guard_active: bool) -> int:
        if guard_active and field in self._vol_guard_fields:
            target = self._vol_guard_target_values.get(field)
            if incoming != target:
                return current
        return incoming

    def _apply_mic_state_locked(
        self, st: DeviceState, data: MicStateData, now: float
    ) -> DeviceState:
        if self._mic_last_seq is not None:
            diff = (data.sequence - self._mic_last_seq) & 0xFFFFFFFF
            if diff >= 0x80000000:
                return st
        self._mic_last_seq = data.sequence
        self._mic_received_at = now

        guard_active = now <= self._mic_guard_until and not data.opt_input_blocked
        vol = data.volume
        muted = data.muted
        if guard_active:
            if self._mic_guard_volume is not None and vol != self._mic_guard_volume:
                vol = st.mic.volume
            if self._mic_guard_muted is not None and muted != self._mic_guard_muted:
                muted = st.mic.muted

        if data.opt_input_blocked:
            self._mic_pending_volume = None
            self._mic_pending_mute = None
            self._mic_guard_until = 0.0

        mic = MicState(
            mode="device" if data.supported else "unavailable",
            supported=data.supported,
            fresh=data.supported,
            volume=vol,
            muted=muted,
            gain_ready=data.gain_ready,
            physical_available=data.physical_available,
            effective_gate=data.effective_gate,
            opt_input_blocked=data.opt_input_blocked,
            volume_clears_mute=data.volume_clears_mute,
            save_state=data.save_state,
            saved_volume=data.saved_volume,
            sequence=data.sequence,
            error=None,
        )
        new_vu = st.vu
        if data.opt_input_blocked and st.vu.mic.state != 0:
            new_vu = replace(st.vu, mic=VuChannelState())
        return replace(st, mic=mic, vu=new_vu)

    def _apply_vu_status_locked(self, st: DeviceState, data: int) -> Optional[VuSnapshot]:
        if not st.vu.subscribed or not self._vu_wanted:
            return None
        status_bytes = ((data >> 8) & 0xFF, data & 0xFF)
        source = "opt" if (status_bytes[0] & 32) else "analog"
        ctx_changed = self._vu_prev_context is not None and self._vu_prev_context != ((data >> 16) & 0xFF)

        new_channels: List[VuChannelState] = []
        for idx, ch in enumerate(st.vu.channels):
            if idx == 2 and st.mic.opt_input_blocked:
                new_channels.append(VuChannelState())
                continue
            sb = status_bytes[1 if idx == 2 else 0]
            if sb & 64:
                if sb & 4:
                    st_code = 3
                elif sb & 128:
                    if sb & 1:
                        st_code = ch.state if (sb & 2) else 0
                    else:
                        st_code = 2
                else:
                    st_code = 0
            else:
                st_code = 0
            source_switched = idx < 2 and source != st.vu.source
            muted = bool(sb & 16)
            if st_code != 1 or source_switched:
                new_channels.append(
                    VuChannelState(
                        state=0 if st_code == 1 else st_code,
                        height=0.0,
                        db=-60.0,
                        muted=muted,
                        overload=False,
                        overload_until=0.0,
                        received_at=0.0,
                    )
                )
            else:
                new_channels.append(
                    replace(
                        ch,
                        muted=muted,
                        overload=False if ctx_changed else ch.overload,
                        overload_until=0.0 if ctx_changed else ch.overload_until,
                    )
                )

        return replace(
            st.vu,
            source=source,
            left=new_channels[0],
            right=new_channels[1],
            mic=new_channels[2],
        )

    def _apply_single_frame_locked(
        self, st: DeviceState, frame: HidFrame, now: float
    ) -> Tuple[DeviceState, Optional[Tuple[str, str]], List[Tuple[int, int, int, bool]]]:
        cmd = frame.cmd
        val = frame.data
        toast: Optional[Tuple[str, str]] = None
        follow_ups: List[Tuple[int, int, int, bool]] = []

        if cmd == Cmd.HARDWARE_VERSION:
            ver = decode_bcd_version(val)
            if ver:
                return replace(st, hardware_version=ver), None, follow_ups

        elif cmd == Cmd.SOFTWARE_VERSION:
            ver = decode_bcd_version(val)
            if ver:
                return replace(st, software_version=ver), None, follow_ups

        elif cmd == Cmd.DEVICE_ID:
            return replace(st, device_id=val), None, follow_ups

        elif cmd == Cmd.UAC_VERSIONS:
            uac1, uac2 = decode_uac_versions(val)
            return replace(st, uac1_version=uac1, uac2_version=uac2), None, follow_ups

        elif cmd == Cmd.WEB_FEATURE_FLAG:
            flag = decode_web_feature_flag(frame)
            if flag is not None:
                mode = feature_flag_to_mode(flag)
                resolved_mode = mode if mode in ("next", "legacy") else st.protocol_mode
                new_st = replace(st, web_feature_flag=flag, protocol_mode=resolved_mode)
                # 若确认为 legacy 固件，按 legacy 规则重解释先前收到的共用命令字
                if resolved_mode == "legacy":
                    if self._raw_auto_standby is not None:
                        new_st = replace(new_st, auto_standby=5 if self._raw_auto_standby == 0 else "off")
                    if self._raw_brightness is not None:
                        new_st = replace(new_st, brightness=max(1, min(3, self._raw_brightness + 1)))
                    if self._raw_auto_screen_off is not None:
                        new_st = replace(new_st, legacy_eq_follow=(self._raw_auto_screen_off == 0))
                return new_st, None, follow_ups

        elif cmd == Cmd.SAMPLING:
            rate, fmt = decode_sampling(val)
            if rate != st.sample_rate or fmt != st.sample_format:
                self._invalidate_vu_locked(now, playback_fmt=sample_rate_to_vu_format(rate, fmt))
                return replace(st, sample_rate=rate, sample_format=fmt), None, follow_ups

        elif cmd == Cmd.OPT_ACTIVE:
            return replace(st, opt_locked=(val == 1)), None, follow_ups

        elif cmd == Cmd.USB_ACTIVE:
            return replace(st, usb_locked=(val == 1)), None, follow_ups

        elif cmd == Cmd.STATE:
            ui_state = decode_device_ui_state(val)
            if ui_state is not None:
                prev_ui = st.device_ui_state
                standby = (ui_state == "standby")
                awake = ui_state not in ("standby", "screenOff")
                self._synced_keys.add("state")
                new_vu = st.vu
                if standby or ui_state not in ("working", "standby", "screenOff"):
                    new_vu = self._cleared_vu_locked(subscribed=False)
                elif prev_ui in ("standby", "factoryReset", "eqFactory") and ui_state in ("working", "screenOff"):
                    # 唤醒或出厂恢复完成后刷新输出与循环范围，并在需要时重新订阅 VU
                    if st.protocol_mode == "next":
                        follow_ups.append((Cmd.OUTPUT_STATE, 0, ProtocolType.READ_NACK, False))
                        follow_ups.append((Cmd.CYCLE_RANGE, 0, ProtocolType.READ_NACK, False))
                    if self._vu_wanted and st.vu.supported:
                        follow_ups.append((Cmd.VU_SUBSCRIPTION, 1, ProtocolType.WRITE_NACK, True))
                    if prev_ui in ("factoryReset", "eqFactory"):
                        toast = ("恢复出厂设置已完成", "success")
                return replace(
                    st,
                    device_ui_state=ui_state,
                    standby=standby,
                    screen_awake=awake,
                    vu=new_vu,
                ), toast, follow_ups

        elif cmd == Cmd.INPUT:
            if val in (0, 1):
                src = "usb" if val == 0 else "opt"
                self._synced_keys.add("input")
                if src != st.input_source:
                    self._invalidate_vu_locked(now)
                return self._apply_scene_tracking_locked(st, replace(st, input_source=src), now), None, follow_ups

        elif cmd == Cmd.FILTER:
            if 0 <= val <= 7:
                self._synced_keys.add("filter")
                return self._apply_scene_tracking_locked(st, replace(st, pcm_filter=val), now), None, follow_ups

        elif cmd == Cmd.GAIN:
            if val in (0, 1):
                self._synced_keys.add("gain")
                return self._apply_scene_tracking_locked(st, replace(st, high_gain=(val == 1)), now), None, follow_ups

        elif cmd == Cmd.AUTO_STANDBY:
            self._raw_auto_standby = val
            if st.protocol_mode == "legacy":
                return replace(st, auto_standby=5 if val == 0 else "off"), None, follow_ups
            decoded_sb = decode_auto_standby(val)
            if decoded_sb is not None:
                return replace(st, auto_standby=decoded_sb), None, follow_ups

        elif cmd == Cmd.BRIGHTNESS:
            self._raw_brightness = val
            if 0 <= val <= 2:
                self._synced_keys.add("brightness")
                return replace(st, brightness=val + 1), None, follow_ups
            if st.protocol_mode == "legacy" and val == 3:
                self._synced_keys.add("brightness")
                return replace(st, brightness=3), None, follow_ups

        elif cmd == Cmd.OPT_INPUT_MODE:
            if val in (0, 1):
                return self._apply_scene_tracking_locked(st, replace(st, opt_input_mode=val), now), None, follow_ups

        elif cmd == Cmd.AUTO_SCREEN_OFF:
            self._raw_auto_screen_off = val
            if st.protocol_mode == "legacy":
                return replace(st, legacy_eq_follow=(val == 0)), None, follow_ups
            decoded_off = decode_auto_screen_off(val)
            if decoded_off is not None:
                return replace(st, auto_screen_off=decoded_off), None, follow_ups

        elif cmd == Cmd.DISPLAY_MODE:
            if val in (0, 1):
                return replace(st, display_mode="volume" if val == 0 else "sampleRate"), None, follow_ups

        elif cmd == Cmd.ANALOG_BALANCE:
            bal = decode_balance(val)
            if bal is not None:
                return self._apply_scene_tracking_locked(st, replace(st, analog_balance=bal), now), None, follow_ups

        elif cmd == Cmd.OPT_BALANCE:
            bal = decode_balance(val)
            if bal is not None:
                return self._apply_scene_tracking_locked(st, replace(st, opt_balance=bal), now), None, follow_ups

        elif cmd == Cmd.REMOTE_DISABLE:
            if val in (0, 1):
                return replace(st, remote_enabled=(val == 0)), None, follow_ups

        elif cmd == Cmd.REMOTE_ARROW:
            if val in (0, 1):
                return replace(st, remote_arrow_action="input" if val == 0 else "mediaTrack"), None, follow_ups

        elif cmd == Cmd.REMOTE_MUTE:
            if val in (0, 1, 2):
                action = {0: "mute", 1: "mediaPlayPause", 2: "adaptive"}[val]
                return replace(st, remote_mute_action=action), None, follow_ups

        elif cmd == Cmd.KNOB_SINGLE:
            parsed = decode_knob_action(val)
            if parsed is not None:
                return replace(st, knob_single_action=parsed[0]), None, follow_ups

        elif cmd == Cmd.KNOB_DOUBLE:
            parsed = decode_knob_action(val)
            if parsed is not None:
                return replace(st, knob_double_action=parsed[0]), None, follow_ups

        elif cmd == Cmd.KNOB_EVENT:
            if frame.protocol_type < ProtocolType.WRITE_NACK:
                return replace(st, knob_event_capabilities=(val & 3)), None, follow_ups

        elif cmd in (Cmd.SCENE_SAVE, Cmd.SCENE_CALL):
            if 1 <= val <= 3:
                slot = val - 1
                if cmd == Cmd.SCENE_CALL:
                    self._scene_recall_slot = slot
                    self._scene_recall_until = now + 1.2
                    if st.protocol_mode == "next":
                        self._output_refresh_at = now + 0.15
                return replace(st, current_scene=slot, screen_awake=True), None, follow_ups

        elif cmd == Cmd.EQ_ENABLE_STATE:
            self._eq_enabled_cache = decode_eq_enable_state(val)
            return self._resolve_eq_index_locked(st, now), None, follow_ups

        elif cmd == Cmd.EQ_CURRENT_CONFIG:
            if 0 <= val <= 2:
                self._eq_slot_cache = val
                return self._resolve_eq_index_locked(st, now), None, follow_ups

        elif cmd == Cmd.SWITCH_MCU_CONFIG:
            if val == 0xFFFFFFFF:
                self._eq_enabled_cache = False
                return self._resolve_eq_index_locked(st, now), None, follow_ups
            if 0 <= val <= 2:
                self._eq_enabled_cache = True
                self._eq_slot_cache = val
                return self._resolve_eq_index_locked(st, now), None, follow_ups

        # Legacy 兼容命令解析
        elif st.protocol_mode == "legacy":
            if cmd in (Cmd.LEGACY_MUTE, Cmd.DATA_MUTE):
                muted = (val == 1)
                return replace(st, analog_muted=muted, opt_muted=muted), None, follow_ups
            if cmd == Cmd.LEGACY_OUTPUT_SWITCH and val in (0, 1, 2):
                mask = {0: int(OutputBit.HP), 1: int(OutputBit.LO), 2: int(OutputBit.HP | OutputBit.LO)}[val]
                self._synced_keys.add("output")
                return replace(st, output_mask=mask), None, follow_ups
            if cmd in (Cmd.LEGACY_VOLUME_BASE + 1, Cmd.LEGACY_VOLUME_BASE + 2, Cmd.LEGACY_VOLUME_BASE + 3):
                ch_idx = cmd - Cmd.LEGACY_VOLUME_BASE
                norm_v = normalize_volume_raw(val)
                field = {1: "hp_volume", 2: "lo_volume", 3: "lo_hp_volume"}[ch_idx]
                picked = self._guard_pick(field, norm_v, getattr(st, field), now <= self._vol_guard_until)
                return replace(st, **{field: picked}), None, follow_ups
            if cmd == Cmd.LEGACY_CHANNEL_BALANCE:
                bal = decode_balance(val)
                if bal is not None:
                    return replace(st, analog_balance=bal), None, follow_ups
            if cmd == Cmd.LEGACY_LINEOUT_MODE and val in (0, 1):
                return replace(st, legacy_lineout_mode=val), None, follow_ups
            if cmd == Cmd.LEGACY_VOLUME_FOLLOW and val in (0, 1):
                return replace(st, legacy_volume_follow=(val == 1)), None, follow_ups

        return st, toast, follow_ups

    def _resolve_eq_index_locked(self, st: DeviceState, now: float) -> DeviceState:
        if self._eq_enabled_cache is False:
            self._synced_keys.add("eq")
            return self._apply_scene_tracking_locked(st, replace(st, eq_index=0), now)
        if self._eq_enabled_cache is True and self._eq_slot_cache is not None:
            idx = max(1, min(3, self._eq_slot_cache + 1))
            self._synced_keys.add("eq")
            return self._apply_scene_tracking_locked(st, replace(st, eq_index=idx), now)
        return st

    def _maybe_mark_ready_locked(self, st: DeviceState) -> DeviceState:
        if st.sync_status == "syncing":
            required = {"output", "state", "input", "eq"} if st.protocol_mode == "legacy" else _SYNC_REQUIRED_KEYS
            if required.issubset(self._synced_keys):
                return replace(st, sync_status="ready")
        return st

    def _apply_scene_tracking_locked(
        self, prev: DeviceState, nxt: DeviceState, now: float
    ) -> DeviceState:
        if self._scene_recall_slot is not None:
            if now <= self._scene_recall_until:
                return replace(nxt, current_scene=self._scene_recall_slot)
            self._scene_recall_slot = None
        if prev.current_scene is not None and nxt.current_scene == prev.current_scene:
            if any(getattr(prev, f) != getattr(nxt, f) for f in _SCENE_TRACKED_FIELDS):
                return replace(nxt, current_scene=None)
        return nxt

    @staticmethod
    def _extract_peq_names(configs: List[PeqConfigInfo]) -> Tuple[str, str, str]:
        defaults = ["EQ1", "EQ2", "EQ3"]
        for idx in range(min(3, len(configs))):
            name = (configs[idx].name or "").strip()
            if name:
                defaults[idx] = name
        return (defaults[0], defaults[1], defaults[2])

    def _cleared_vu_locked(
        self, *, subscribed: bool, supported: Optional[bool] = None
    ) -> VuSnapshot:
        self._vu_prev_seq = None
        self._vu_prev_context = None
        self._vu_prev_sig = None
        self._vu_last_frame_at = 0.0
        cur = self._state.vu
        return VuSnapshot(
            supported=cur.supported if supported is None else supported,
            subscribed=subscribed,
            source=cur.source,
            left=VuChannelState(),
            right=VuChannelState(),
            mic=VuChannelState(),
            meter_epoch=cur.meter_epoch + 1,
        )

    def _invalidate_vu_locked(
        self,
        now: float,
        *,
        playback_fmt: Optional[int] = None,
        source: Optional[str] = None,
    ) -> None:
        self._vu_invalidate_until = now + self.VU_EXPIRE_SEC
        self._vu_invalidate_fmt = playback_fmt
        self._vu_invalidate_src = source

    def _expire_vu_locked(self, now: float) -> Optional[VuSnapshot]:
        vu = self._state.vu
        changed = False
        updated: List[VuChannelState] = []
        for ch in vu.channels:
            if ch.received_at > 0 and (now - ch.received_at) >= self.VU_EXPIRE_SEC:
                updated.append(
                    VuChannelState(
                        state=0,
                        height=0.0,
                        db=-60.0,
                        muted=ch.muted,
                        overload=False,
                        overload_until=0.0,
                        received_at=0.0,
                    )
                )
                changed = True
            elif ch.overload and ch.overload_until > 0 and now >= ch.overload_until:
                updated.append(replace(ch, overload=False, overload_until=0.0))
                changed = True
            else:
                updated.append(ch)
        if not changed:
            return None
        return replace(vu, left=updated[0], right=updated[1], mic=updated[2])

    # ------------------------------------------------------------------
    # 写命令辅助
    # ------------------------------------------------------------------

    def _send_cmd(
        self,
        cmd: int,
        data: int = 0,
        protocol_type: int = ProtocolType.WRITE_NACK,
        *,
        total_frame_len: int = 1,
        cur_frame: int = 1,
        include_crc: Optional[bool] = None,
    ) -> bool:
        report = encode_hid_report(
            cmd=cmd,
            data=data,
            protocol_type=protocol_type,
            total_frame_len=total_frame_len,
            cur_frame=cur_frame,
            include_crc=include_crc,
        )
        return self._transport.send(report)

    def _collect_pending_volume_reports_locked(self, now: float) -> List[bytes]:
        reports: List[bytes] = []
        st = self._state

        if self._vol_pending_legacy_target is not None:
            target_idx = self._vol_pending_legacy_target
            self._vol_pending_legacy_target = None
            field = {0: "hp_volume", 1: "lo_volume", 2: "lo_hp_volume"}[target_idx]
            reports.append(
                encode_hid_report(
                    Cmd.LEGACY_VOLUME_BASE + target_idx + 1,
                    getattr(st, field),
                    ProtocolType.WRITE_NACK,
                )
            )
        else:
            for field in list(self._vol_pending_fields):
                reports.append(build_output_write_report(field, getattr(st, field)))
            self._vol_pending_fields.clear()

            if self._vol_pending_mute:
                self._vol_pending_mute = False
                reports.append(
                    build_output_write_report("mute", encode_mute_word(st.analog_muted, st.opt_muted))
                )

        if reports:
            self._vol_last_sent_at = now
            self._vol_guard_until = max(self._vol_guard_until, now + self.ECHO_GUARD_SEC)
        return reports

    def _collect_pending_mic_reports_locked(self, now: float) -> List[bytes]:
        reports: List[bytes] = []
        if self._mic_pending_volume is not None:
            vol = self._mic_pending_volume
            self._mic_pending_volume = None
            reports.append(
                encode_hid_report(Cmd.MIC_VOLUME, vol, ProtocolType.WRITE_NACK, include_crc=True)
            )
        if self._mic_pending_mute is not None:
            muted = self._mic_pending_mute
            self._mic_pending_mute = None
            reports.append(
                encode_hid_report(Cmd.MIC_MUTE, 1 if muted else 0, ProtocolType.WRITE_NACK, include_crc=True)
            )
        if reports:
            self._mic_last_sent_at = now
            self._mic_guard_until = max(self._mic_guard_until, now + self.ECHO_GUARD_SEC)
        return reports

    def _schedule_volume_flush_locked(self, now: float) -> List[bytes]:
        if (now - self._vol_last_sent_at) >= self.VOLUME_THROTTLE_SEC:
            return self._collect_pending_volume_reports_locked(now)
        return []

    def _schedule_mic_flush_locked(self, now: float) -> List[bytes]:
        if (now - self._mic_last_sent_at) >= self.MIC_THROTTLE_SEC:
            return self._collect_pending_mic_reports_locked(now)
        return []

    def _can_control_locked(self, *, allow_standby: bool = False) -> bool:
        st = self._state
        if not st.connected:
            return False
        if not allow_standby and st.standby:
            return False
        if st.is_device_busy:
            return False
        return True

    def _send_next_output_state_locked(self, st: DeviceState, now: float) -> bytes:
        word = encode_output_state_word(
            output_mask=st.output_mask,
            fixed_0db=st.fixed_0db,
            volume_linked=st.volume_linked,
            control_target=st.control_target,
            peq_route=st.peq_route,
        )
        self._output_refresh_at = now + 0.22
        return build_output_write_report("state", word)

    # ------------------------------------------------------------------
    # 对外控制接口
    # ------------------------------------------------------------------

    def set_standby(self, standby: bool) -> bool:
        """切换设备待机 / 唤醒。"""
        target = bool(standby)
        with self._lock:
            if not self._can_control_locked(allow_standby=True):
                return False
            new_vu = self._cleared_vu_locked(subscribed=False) if target else self._state.vu
            self._state = replace(
                self._state,
                standby=target,
                device_ui_state="standby" if target else "working",
                screen_awake=not target,
                vu=new_vu,
            )
            snap = self._state
        ok = self._send_cmd(Cmd.STATE, 2 if target else 1, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        if target:
            self._emit_vu(snap.vu)
        return ok

    def set_input(self, source: str) -> bool:
        """切换输入源：'usb' | 'opt'。"""
        if source not in ("usb", "opt"):
            raise ValueError(f"Unsupported input source: {source}")
        now = self._clock()
        with self._lock:
            if not self._can_control_locked():
                return False
            self._invalidate_vu_locked(now)
            self._state = self._apply_scene_tracking_locked(
                self._state, replace(self._state, input_source=source, screen_awake=True), now
            )
            snap = self._state
        ok = self._send_cmd(Cmd.INPUT, 0 if source == "usb" else 1, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def toggle_output_bit(self, bit: int) -> bool:
        """独立切换某一路输出（OutputBit.LO=1 / HP=2 / OPT=4），至少保留 1 路。"""
        bit_val = int(bit) & int(OutputBit.ALL)
        if bit_val == 0:
            return False
        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            if st.fixed_0db and (bit_val & OutputBit.HP):
                return False
            new_mask = st.output_mask ^ bit_val
        return self.set_output_mask(new_mask)

    def set_output_mask(self, mask: int) -> bool:
        """设置输出路由位掩码（1..7）。"""
        new_mask = int(mask) & int(OutputBit.ALL)
        now = self._clock()
        report: Optional[bytes] = None
        legacy_route: Optional[int] = None

        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            if st.protocol_mode == "legacy":
                analog_bits = new_mask & (OutputBit.LO | OutputBit.HP)
                if analog_bits == 0:
                    return False
                legacy_route = {
                    int(OutputBit.HP): 0,
                    int(OutputBit.LO): 1,
                    int(OutputBit.HP | OutputBit.LO): 2,
                }[analog_bits]
                new_st = replace(st, output_mask=analog_bits, screen_awake=True)
                self._state = new_st
                snap = new_st
            else:
                if not is_valid_output_mask(new_mask, st.fixed_0db):
                    return False
                analog = has_analog_output(new_mask)
                opt = has_opt_output(new_mask)
                target = st.control_target
                if not st.fixed_0db:
                    if target == "analog" and not analog:
                        target = "opt"
                    elif target == "opt" and not opt:
                        target = "analog"
                linked = st.volume_linked and analog and opt
                fixed_out = new_mask if st.fixed_0db else st.fixed_output_mask
                new_st = self._apply_scene_tracking_locked(
                    st,
                    replace(
                        st,
                        output_mask=new_mask,
                        fixed_output_mask=fixed_out,
                        volume_linked=linked,
                        control_target=target,
                        screen_awake=True,
                    ),
                    now,
                )
                self._state = new_st
                snap = new_st
                report = self._send_next_output_state_locked(new_st, now)

        if legacy_route is not None:
            ok = self._send_cmd(Cmd.LEGACY_OUTPUT_SWITCH, legacy_route, ProtocolType.WRITE_NACK)
        else:
            ok = self._transport.send(report) if report else False
        self._emit_state(snap)
        return ok

    def set_fixed_0db(self, enabled: bool) -> bool:
        """开启 / 关闭 0dB 固定输出（开启时自动切至无 HP 的安全输出组合）。"""
        want = bool(enabled)
        now = self._clock()
        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            if want == st.fixed_0db:
                return True
            if want:
                restore = FixedRestoreSnapshot(
                    valid=True,
                    output_mask=st.output_mask,
                    volume_linked=st.volume_linked,
                    control_target=st.control_target,
                    analog_muted=st.analog_muted,
                    opt_muted=st.opt_muted,
                    hp_volume=st.hp_volume,
                    lo_volume=st.lo_volume,
                    lo_hp_volume=st.lo_hp_volume,
                    opt_volume=st.opt_volume,
                )
                safe_mask = st.fixed_output_mask & (OutputBit.LO | OutputBit.OPT)
                if not safe_mask:
                    safe_mask = int(OutputBit.LO | OutputBit.OPT)
                new_st = self._apply_scene_tracking_locked(
                    st,
                    replace(
                        st,
                        fixed_0db=True,
                        fixed_restore_snapshot=restore,
                        output_mask=safe_mask,
                        volume_linked=False,
                        screen_awake=True,
                    ),
                    now,
                )
            else:
                r = st.fixed_restore_snapshot
                restored_mask = r.output_mask if (r and r.valid and is_valid_output_mask(r.output_mask)) else int(OutputBit.ALL)
                analog = has_analog_output(restored_mask)
                opt = has_opt_output(restored_mask)
                restored_target = (r.control_target if r else st.control_target)
                if restored_target == "analog" and not analog:
                    restored_target = "opt"
                elif restored_target == "opt" and not opt:
                    restored_target = "analog"
                restored_linked = bool(r and r.volume_linked and analog and opt)
                new_st = self._apply_scene_tracking_locked(
                    st,
                    replace(
                        st,
                        fixed_0db=False,
                        output_mask=restored_mask,
                        hp_volume=r.hp_volume if r else st.hp_volume,
                        lo_volume=r.lo_volume if r else st.lo_volume,
                        lo_hp_volume=r.lo_hp_volume if r else st.lo_hp_volume,
                        opt_volume=r.opt_volume if r else st.opt_volume,
                        volume_linked=restored_linked,
                        control_target=restored_target,
                        screen_awake=True,
                    ),
                    now,
                )
            self._state = new_st
            snap = new_st
            report = self._send_next_output_state_locked(new_st, now)

        ok = self._transport.send(report)
        self._emit_state(snap)
        return ok

    def set_volume_linked(self, linked: bool) -> bool:
        """开启 / 关闭模拟与光纤音量联动（需同时开启模拟与光纤且非 0dB 固定）。"""
        want = bool(linked)
        now = self._clock()
        mute_report: Optional[bytes] = None

        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            if want and (st.fixed_0db or not st.has_analog_output or not st.has_opt_output):
                return False
            analog_m = st.analog_muted
            opt_m = st.opt_muted
            if want and (analog_m or opt_m):
                analog_m = True
                opt_m = True
            new_st = self._apply_scene_tracking_locked(
                st,
                replace(
                    st,
                    volume_linked=want,
                    analog_muted=analog_m,
                    opt_muted=opt_m,
                    screen_awake=True,
                ),
                now,
            )
            self._state = new_st
            snap = new_st
            state_report = self._send_next_output_state_locked(new_st, now)
            if analog_m != st.analog_muted or opt_m != st.opt_muted:
                mute_report = build_output_write_report("mute", encode_mute_word(analog_m, opt_m))

        ok = self._transport.send(state_report)
        if mute_report is not None:
            self._transport.send(mute_report)
        self._emit_state(snap)
        return ok

    def set_control_target(self, target: str) -> bool:
        """切换主旋钮/滑块当前音量调节目标：'analog' | 'opt'。"""
        if target not in ("analog", "opt"):
            raise ValueError(f"Unsupported control target: {target}")
        now = self._clock()
        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            if st.fixed_0db or st.volume_linked:
                return False
            if target == "analog" and not st.has_analog_output:
                return False
            if target == "opt" and not st.has_opt_output:
                return False
            self._invalidate_vu_locked(now, source=target)
            new_st = self._apply_scene_tracking_locked(
                st, replace(st, control_target=target, screen_awake=True), now
            )
            self._state = new_st
            snap = new_st
            report = self._send_next_output_state_locked(new_st, now)

        ok = self._transport.send(report)
        self._emit_state(snap)
        return ok

    def set_main_volume_raw(self, raw: int) -> bool:
        """设置主音量（0..990），内置 70ms 节流与 1200ms 回显保护窗口。"""
        now = self._clock()
        reports: List[bytes] = []

        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False

            norm_raw = normalize_volume_raw(raw)

            if st.protocol_mode == "legacy":
                ch = st.active_analog_channel
                field = {"hp": "hp_volume", "lo": "lo_volume", "loHp": "lo_hp_volume"}[ch]
                target_idx = {"hp": 0, "lo": 1, "loHp": 2}[ch]
                if getattr(st, field) == norm_raw:
                    return True
                new_st = replace(st, **{field: norm_raw}, screen_awake=True)
                self._state = new_st
                snap = new_st
                self._vol_pending_legacy_target = target_idx
                self._vol_guard_fields.add(field)
                self._vol_guard_target_values[field] = norm_raw
                self._vol_guard_until = now + self.ECHO_GUARD_SEC
                reports = self._schedule_volume_flush_locked(now)
            else:
                if st.fixed_0db:
                    # 0dB 固定模式下调音量仅触发解除静音
                    if (st.has_analog_output and st.analog_muted) or (st.has_opt_output and st.opt_muted):
                        new_analog_m = False if st.has_analog_output else st.analog_muted
                        new_opt_m = False if st.has_opt_output else st.opt_muted
                        new_st = replace(
                            st, analog_muted=new_analog_m, opt_muted=new_opt_m, screen_awake=True
                        )
                        self._state = new_st
                        snap = new_st
                        self._vol_pending_mute = True
                        self._vol_guard_analog_mute = True
                        self._vol_guard_opt_mute = True
                        self._vol_guard_target_values["analog_muted"] = new_analog_m
                        self._vol_guard_target_values["opt_muted"] = new_opt_m
                        self._vol_guard_until = now + self.ECHO_GUARD_SEC
                        reports = self._schedule_volume_flush_locked(now)
                    else:
                        return False
                else:
                    target = st.effective_control_target
                    if target is None:
                        return False

                    analog_field = {
                        "hp": "hp_volume",
                        "lo": "lo_volume",
                        "loHp": "lo_hp_volume",
                    }[st.active_analog_channel]

                    if st.volume_linked and st.has_analog_output and st.has_opt_output:
                        cur_analog = st.active_analog_volume
                        cur_opt = st.opt_volume
                        delta = norm_raw - max(cur_analog, cur_opt)
                        if delta == 0:
                            return False
                        clamped_delta = max(
                            -min(cur_analog, cur_opt),
                            min(VOLUME_RAW_MAX - max(cur_analog, cur_opt), delta),
                        )
                        if clamped_delta == 0:
                            return False
                        new_analog = max(VOLUME_RAW_MIN, min(VOLUME_RAW_MAX, cur_analog + clamped_delta))
                        new_opt = max(VOLUME_RAW_MIN, min(VOLUME_RAW_MAX, cur_opt + clamped_delta))
                        mute_changed = st.analog_muted or st.opt_muted
                        new_st = self._apply_scene_tracking_locked(
                            st,
                            replace(
                                st,
                                **{analog_field: new_analog},
                                opt_volume=new_opt,
                                analog_muted=False,
                                opt_muted=False,
                                screen_awake=True,
                            ),
                            now,
                        )
                        self._state = new_st
                        snap = new_st
                        # 对齐 mod_20351.js tq()：联动模式下仅发送模拟侧音量帧，固件自动同步光纤音量
                        self._vol_pending_fields.add(analog_field)
                        self._vol_guard_fields.add(analog_field)
                        self._vol_guard_fields.add("opt_volume")
                        self._vol_guard_target_values[analog_field] = new_analog
                        self._vol_guard_target_values["opt_volume"] = new_opt
                        if mute_changed:
                            self._vol_pending_mute = True
                            self._vol_guard_analog_mute = True
                            self._vol_guard_opt_mute = True
                            self._vol_guard_target_values["analog_muted"] = False
                            self._vol_guard_target_values["opt_muted"] = False
                        self._vol_guard_until = now + self.ECHO_GUARD_SEC
                        reports = self._schedule_volume_flush_locked(now)
                    else:
                        if target == "analog":
                            cur_val = getattr(st, analog_field)
                            if norm_raw == cur_val and not st.analog_muted:
                                return False
                            mute_changed = st.analog_muted
                            new_st = self._apply_scene_tracking_locked(
                                st,
                                replace(st, **{analog_field: norm_raw}, analog_muted=False, screen_awake=True),
                                now,
                            )
                            self._state = new_st
                            snap = new_st
                            self._vol_pending_fields.add(analog_field)
                            self._vol_guard_fields.add(analog_field)
                            self._vol_guard_target_values[analog_field] = norm_raw
                            if mute_changed:
                                self._vol_pending_mute = True
                                self._vol_guard_analog_mute = True
                                self._vol_guard_target_values["analog_muted"] = False
                            self._vol_guard_until = now + self.ECHO_GUARD_SEC
                            reports = self._schedule_volume_flush_locked(now)
                        else:
                            if norm_raw == st.opt_volume and not st.opt_muted:
                                return False
                            mute_changed = st.opt_muted
                            new_st = self._apply_scene_tracking_locked(
                                st,
                                replace(st, opt_volume=norm_raw, opt_muted=False, screen_awake=True),
                                now,
                            )
                            self._state = new_st
                            snap = new_st
                            self._vol_pending_fields.add("opt_volume")
                            self._vol_guard_fields.add("opt_volume")
                            self._vol_guard_target_values["opt_volume"] = norm_raw
                            if mute_changed:
                                self._vol_pending_mute = True
                                self._vol_guard_opt_mute = True
                                self._vol_guard_target_values["opt_muted"] = False
                            self._vol_guard_until = now + self.ECHO_GUARD_SEC
                            reports = self._schedule_volume_flush_locked(now)

        for rep in reports:
            self._transport.send(rep)
        self._emit_state(snap)
        return True

    def step_main_volume(self, delta_steps: int) -> bool:
        """按非均匀官方步进（<= -10dB 为 1dB，> -10dB 为 0.5dB）调整主音量。"""
        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            if st.fixed_0db:
                target_raw = VOLUME_RAW_MAX
            else:
                target_raw = step_volume_raw(st.main_volume_raw, delta_steps)
                if target_raw == st.main_volume_raw and not st.main_muted:
                    return False
        return self.set_main_volume_raw(target_raw)

    def toggle_mute(self) -> bool:
        """切换当前有效输出通道静音状态。"""
        now = self._clock()
        legacy_mute: Optional[bool] = None
        mute_report: Optional[bytes] = None

        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            if st.protocol_mode == "legacy":
                new_m = not st.analog_muted
                new_st = replace(st, analog_muted=new_m, opt_muted=new_m, screen_awake=True)
                self._state = new_st
                snap = new_st
                legacy_mute = new_m
            else:
                new_analog = st.analog_muted
                new_opt = st.opt_muted
                if st.fixed_0db:
                    nxt = not st.main_muted
                    if st.has_analog_output:
                        new_analog = nxt
                    if st.has_opt_output:
                        new_opt = nxt
                elif st.volume_linked and st.has_analog_output and st.has_opt_output:
                    nxt = not st.main_muted
                    new_analog = nxt
                    new_opt = nxt
                else:
                    target = st.effective_control_target
                    if target == "analog":
                        new_analog = not st.analog_muted
                    elif target == "opt":
                        new_opt = not st.opt_muted
                    else:
                        return False

                new_st = replace(st, analog_muted=new_analog, opt_muted=new_opt, screen_awake=True)
                self._state = new_st
                snap = new_st
                self._vol_guard_analog_mute = True
                self._vol_guard_opt_mute = True
                self._vol_guard_target_values["analog_muted"] = new_analog
                self._vol_guard_target_values["opt_muted"] = new_opt
                self._vol_guard_until = now + self.ECHO_GUARD_SEC
                self._vol_pending_mute = False
                mute_report = build_output_write_report("mute", encode_mute_word(new_analog, new_opt))

        if legacy_mute is not None:
            ok = self._send_cmd(Cmd.LEGACY_MUTE, 1 if legacy_mute else 0, ProtocolType.WRITE_NACK)
        else:
            ok = self._transport.send(mute_report) if mute_report else False
        self._emit_state(snap)
        return ok

    def set_high_gain(self, enabled: bool) -> bool:
        """设置耳机增益（False=低增益 L，True=高增益 H）。"""
        want = bool(enabled)
        now = self._clock()
        with self._lock:
            if not self._can_control_locked():
                return False
            self._state = self._apply_scene_tracking_locked(
                self._state, replace(self._state, high_gain=want, screen_awake=True), now
            )
            snap = self._state
        ok = self._send_cmd(Cmd.GAIN, 1 if want else 0, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_eq_index(self, index: int) -> bool:
        """切换机内 PEQ 槽位：0=OFF, 1=EQ1, 2=EQ2, 3=EQ3。"""
        idx = max(0, min(3, int(index)))
        now = self._clock()
        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            is_legacy = st.protocol_mode == "legacy"
            self._eq_enabled_cache = (idx > 0)
            if idx > 0:
                self._eq_slot_cache = idx - 1
            self._state = self._apply_scene_tracking_locked(
                st, replace(st, eq_index=idx, screen_awake=True), now
            )
            snap = self._state

        if idx == 0:
            ok = self._send_cmd(Cmd.SWITCH_MCU_CONFIG, 0xFFFFFFFF, ProtocolType.WRITE_NACK)
            self._send_cmd(Cmd.EQ_ENABLE_STATE, 0, ProtocolType.READ_NACK)
        elif is_legacy:
            ok = self._send_cmd(Cmd.SWITCH_MCU_CONFIG, idx - 1, ProtocolType.WRITE_NACK)
            self._send_cmd(Cmd.EQ_ENABLE_STATE, 0, ProtocolType.READ_NACK)
            self._send_cmd(Cmd.EQ_CURRENT_CONFIG, 0, ProtocolType.READ_NACK)
        else:
            # 严格遵循 mod_20351.js tA(e)：Next 协议开启 EQ1-3 写入 0x1206 (slot 0..2)
            ok = self._send_cmd(Cmd.EQ_CURRENT_CONFIG, idx - 1, ProtocolType.WRITE_NACK)
            self._send_cmd(Cmd.EQ_ENABLE_STATE, 0, ProtocolType.READ_NACK)
            self._send_cmd(Cmd.EQ_CURRENT_CONFIG, 0, ProtocolType.READ_NACK)
        self._emit_state(snap)
        return ok

    def set_peq_route(self, route: str) -> bool:
        """设置 PEQ 作用路由：'analog' | 'opt' | 'both'。"""
        if route not in PEQ_ROUTE_TO_CODE:
            raise ValueError(f"Unsupported PEQ route: {route}")
        now = self._clock()
        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            new_st = self._apply_scene_tracking_locked(
                st, replace(st, peq_route=route, screen_awake=True), now
            )
            self._state = new_st
            snap = new_st
            report = self._send_next_output_state_locked(new_st, now)

        ok = self._transport.send(report)
        self._emit_state(snap)
        return ok

    def set_mic_volume(self, volume: int) -> bool:
        """设置硬件麦克风音量（0..100），带 60ms 节流与 1200ms 回显保护。"""
        vol = max(0, min(100, int(round(volume))))
        now = self._clock()
        reports: List[bytes] = []
        toast_msg: Optional[str] = None

        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            if st.mic.opt_input_blocked:
                toast_msg = "当前为光纤输入模式，硬件麦克风不可调节"
            elif not st.mic.can_control:
                return False
            else:
                new_muted = False if (st.mic.volume_clears_mute and st.mic.muted) else st.mic.muted
                new_mic = replace(st.mic, volume=vol, muted=new_muted)
                self._state = replace(st, mic=new_mic)
                snap = self._state
                self._mic_pending_volume = vol
                self._mic_guard_volume = vol
                if new_muted != st.mic.muted:
                    self._mic_guard_muted = new_muted
                self._mic_guard_until = now + self.ECHO_GUARD_SEC
                reports = self._schedule_mic_flush_locked(now)

        if toast_msg is not None:
            self._emit_toast(toast_msg, "warning")
            return False

        for rep in reports:
            self._transport.send(rep)
        self._emit_state(snap)
        return True

    def set_mic_muted(self, muted: bool) -> bool:
        """设置硬件麦克风静音状态。"""
        want = bool(muted)
        now = self._clock()
        toast_msg: Optional[str] = None

        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            if st.mic.opt_input_blocked:
                toast_msg = "当前为光纤输入模式，硬件麦克风不可调节"
            elif not st.mic.can_control:
                return False
            else:
                new_mic = replace(st.mic, muted=want)
                self._state = replace(st, mic=new_mic)
                snap = self._state
                self._mic_pending_mute = None
                self._mic_guard_muted = want
                self._mic_guard_until = now + self.ECHO_GUARD_SEC

        if toast_msg is not None:
            self._emit_toast(toast_msg, "warning")
            return False

        ok = self._send_cmd(Cmd.MIC_MUTE, 1 if want else 0, ProtocolType.WRITE_NACK, include_crc=True)
        self._emit_state(snap)
        return ok

    def toggle_mic_mute(self) -> bool:
        """切换硬件麦克风静音。"""
        with self._lock:
            target = not self._state.mic.muted
        return self.set_mic_muted(target)

    def call_scene(self, slot: int) -> bool:
        """调用机内场景预设（slot: 0=C1, 1=C2, 2=C3）。"""
        s = max(0, min(2, int(slot)))
        now = self._clock()
        with self._lock:
            if not self._can_control_locked():
                return False
            self._scene_recall_slot = s
            self._scene_recall_until = now + 1.2
            self._state = replace(self._state, current_scene=s, screen_awake=True)
            if self._state.protocol_mode == "next":
                self._output_refresh_at = now + 0.16
            snap = self._state

        ok = self._send_cmd(Cmd.SCENE_CALL, s + 1, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def save_scene(self, slot: int) -> bool:
        """将当前配置保存到机内场景预设（slot: 0=C1, 1=C2, 2=C3）。"""
        s = max(0, min(2, int(slot)))
        with self._lock:
            if not self._can_control_locked():
                return False
            self._state = replace(self._state, current_scene=s, screen_awake=True)
            snap = self._state

        ok = self._send_cmd(Cmd.SCENE_SAVE, s + 1, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        if ok:
            self._emit_toast(f"当前设置已保存到场景 C{s + 1}", "success")
        return ok

    def set_pcm_filter(self, filter_idx: int) -> bool:
        """设置 PCM 滤波器（0..7 对应 F-1..F-8）。"""
        idx = max(0, min(7, int(filter_idx)))
        now = self._clock()
        with self._lock:
            if not self._can_control_locked():
                return False
            self._state = self._apply_scene_tracking_locked(
                self._state, replace(self._state, pcm_filter=idx, screen_awake=True), now
            )
            snap = self._state
        ok = self._send_cmd(Cmd.FILTER, idx, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_analog_balance(self, balance: int) -> bool:
        """设置模拟声道平衡（-19..+19，负数为左偏，正数为右偏）。"""
        val = max(-19, min(19, int(round(balance))))
        now = self._clock()
        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            cmd = Cmd.LEGACY_CHANNEL_BALANCE if st.protocol_mode == "legacy" else Cmd.ANALOG_BALANCE
            self._state = self._apply_scene_tracking_locked(
                st, replace(st, analog_balance=val, screen_awake=True), now
            )
            snap = self._state
        ok = self._send_cmd(cmd, encode_balance(val), ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_opt_balance(self, balance: int) -> bool:
        """设置光纤声道平衡（-19..+19，仅 Next 协议支持）。"""
        val = max(-19, min(19, int(round(balance))))
        now = self._clock()
        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            self._state = self._apply_scene_tracking_locked(
                st, replace(st, opt_balance=val, screen_awake=True), now
            )
            snap = self._state
        ok = self._send_cmd(Cmd.OPT_BALANCE, encode_balance(val), ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_opt_input_mode(self, mode: int) -> bool:
        """设置光纤输入模式（0=OPT d-1, 1=OPT d-2）。"""
        m = 1 if int(mode) == 1 else 0
        now = self._clock()
        with self._lock:
            if not self._can_control_locked():
                return False
            self._state = self._apply_scene_tracking_locked(
                self._state, replace(self._state, opt_input_mode=m, screen_awake=True), now
            )
            snap = self._state
        ok = self._send_cmd(Cmd.OPT_INPUT_MODE, m, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_brightness(self, level: int) -> bool:
        """设置屏幕亮度（1=低, 2=中, 3=高）。"""
        lvl = max(1, min(3, int(level)))
        with self._lock:
            if not self._can_control_locked():
                return False
            self._state = replace(self._state, brightness=lvl, screen_awake=True)
            snap = self._state
        ok = self._send_cmd(Cmd.BRIGHTNESS, lvl - 1, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_auto_screen_off(self, timeout: Union[int, str]) -> bool:
        """设置自动息屏超时：5 | 10 | 30 | 60 | 'off'。"""
        if timeout not in AUTO_SCREEN_OFF_VALUES:
            raise ValueError(f"Unsupported auto_screen_off: {timeout}")
        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            self._state = replace(st, auto_screen_off=timeout, screen_awake=True)
            snap = self._state
        ok = self._send_cmd(Cmd.AUTO_SCREEN_OFF, encode_auto_screen_off(timeout), ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_display_mode(self, mode: str) -> bool:
        """设置常驻显示模式：'volume' | 'sampleRate'。"""
        if mode not in ("volume", "sampleRate"):
            raise ValueError(f"Unsupported display mode: {mode}")
        with self._lock:
            if not self._can_control_locked():
                return False
            self._state = replace(self._state, display_mode=mode, screen_awake=True)
            snap = self._state
        ok = self._send_cmd(Cmd.DISPLAY_MODE, 0 if mode == "volume" else 1, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_auto_standby(self, timeout: Union[int, str]) -> bool:
        """设置自动待机超时：1 | 5 | 10 | 'off'。"""
        if timeout not in AUTO_STANDBY_TO_RAW:
            raise ValueError(f"Unsupported auto_standby: {timeout}")
        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            raw = (1 if timeout == "off" else 0) if st.protocol_mode == "legacy" else encode_auto_standby(timeout)
            self._state = replace(st, auto_standby=timeout, screen_awake=True)
            snap = self._state
        ok = self._send_cmd(Cmd.AUTO_STANDBY, raw, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_remote_enabled(self, enabled: bool) -> bool:
        """启用 / 禁用红外遥控器。"""
        want = bool(enabled)
        with self._lock:
            if not self._can_control_locked():
                return False
            self._state = replace(self._state, remote_enabled=want, screen_awake=True)
            snap = self._state
        # 协议字段为 remoteDisable（0=启用, 1=禁用）
        ok = self._send_cmd(Cmd.REMOTE_DISABLE, 0 if want else 1, ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_remote_arrow(self, action: str) -> bool:
        """设置遥控器方向键功能：'input' | 'mediaTrack'。"""
        if action not in REMOTE_ARROW_TO_RAW:
            raise ValueError(f"Unsupported remote arrow action: {action}")
        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            self._state = replace(st, remote_arrow_action=action, screen_awake=True)
            snap = self._state
        ok = self._send_cmd(Cmd.REMOTE_ARROW, REMOTE_ARROW_TO_RAW[action], ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_remote_mute(self, action: str) -> bool:
        """设置遥控器静音键功能：'mute' | 'mediaPlayPause' | 'adaptive'。"""
        if action not in REMOTE_MUTE_TO_RAW:
            raise ValueError(f"Unsupported remote mute action: {action}")
        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            self._state = replace(st, remote_mute_action=action, screen_awake=True)
            snap = self._state
        ok = self._send_cmd(Cmd.REMOTE_MUTE, REMOTE_MUTE_TO_RAW[action], ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_knob_single(self, action: str) -> bool:
        """设置前面板旋钮单击动作（17 种合法动作之一）。"""
        if action not in KNOB_ACTION_TO_CODE:
            raise ValueError(f"Unsupported knob action: {action}")
        with self._lock:
            if not self._can_control_locked():
                return False
            self._state = replace(self._state, knob_single_action=action, screen_awake=True)
            snap = self._state
        ok = self._send_cmd(Cmd.KNOB_SINGLE, encode_knob_action(action), ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def set_knob_double(self, action: str) -> bool:
        """设置前面板旋钮双击动作（17 种合法动作之一）。"""
        if action not in KNOB_ACTION_TO_CODE:
            raise ValueError(f"Unsupported knob action: {action}")
        with self._lock:
            if not self._can_control_locked():
                return False
            self._state = replace(self._state, knob_double_action=action, screen_awake=True)
            snap = self._state
        ok = self._send_cmd(Cmd.KNOB_DOUBLE, encode_knob_action(action), ProtocolType.WRITE_NACK)
        self._emit_state(snap)
        return ok

    def trigger_knob_event(self, kind: str) -> bool:
        """软件模拟触发旋钮单击 / 双击测试事件：'single' | 'double'。"""
        if kind not in ("single", "double"):
            raise ValueError(f"Unsupported knob event kind: {kind}")
        now = self._clock()
        with self._lock:
            st = self._state
            if not self._can_control_locked():
                return False
            if st.protocol_mode == "next":
                self._output_refresh_at = now + 0.18
        return self._send_cmd(Cmd.KNOB_EVENT, 1 if kind == "single" else 2, ProtocolType.WRITE_NACK)

    def toggle_cycle_bit(self, group: str, bit: int) -> bool:
        """翻转指定循环范围的单个掩码位（至少保留 1 项）。"""
        canon = CYCLE_GROUP_ALIASES.get(group)
        if canon is None:
            raise ValueError(f"Unsupported cycle range group: {group}")
        attr = _CYCLE_STATE_ATTR[canon]
        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            cur_mask = getattr(st, attr)
            new_mask = (cur_mask ^ int(bit)) & CYCLE_MAX_MASKS[canon]
        if new_mask == 0:
            self._emit_toast("循环范围至少需保留 1 个有效选项", "warning")
            return False
        return self.set_cycle_mask(canon, new_mask)

    def set_cycle_mask(self, group: str, mask: int) -> bool:
        """直接设置循环范围掩码（group: output/fixed_output/peq_route/filter/eq/scene）。"""
        canon = CYCLE_GROUP_ALIASES.get(group)
        if canon is None:
            raise ValueError(f"Unsupported cycle range group: {group}")
        max_mask = CYCLE_MAX_MASKS[canon]
        val = int(mask) & max_mask
        if val < 1:
            self._emit_toast("循环范围至少需保留 1 个有效选项", "warning")
            return False
        attr = _CYCLE_STATE_ATTR[canon]
        with self._lock:
            st = self._state
            if not self._can_control_locked() or st.protocol_mode != "next":
                return False
            self._state = replace(st, **{attr: val}, screen_awake=True)
            snap = self._state
        report = build_cycle_write_report(canon, val)
        ok = self._transport.send(report)
        self._emit_state(snap)
        return ok

    def factory_reset(self, include_peq: bool = False) -> bool:
        """恢复出厂设置（可选同时重置机内 PEQ 配置）。"""
        with self._lock:
            if not self._can_control_locked(allow_standby=True):
                return False
            new_vu = self._cleared_vu_locked(subscribed=False)
            self._state = replace(
                self._state,
                device_ui_state="factoryReset",
                vu=new_vu,
            )
            snap = self._state

        self._emit_state(snap)
        self._emit_vu(snap.vu)
        if include_peq:
            self._send_cmd(Cmd.PEQ_FACTORY_RESET, 1, ProtocolType.WRITE_NACK)
            time.sleep(0.08)
        ok = self._send_cmd(Cmd.FACTORY_RESET, 1, ProtocolType.WRITE_NACK)
        if ok:
            self._emit_toast("已发送恢复出厂设置指令，等待设备重启…", "info")
        return ok
