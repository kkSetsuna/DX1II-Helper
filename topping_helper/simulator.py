"""Topping 多机型硬件协议模拟器（支持 DX1 II / DX5 II / E50 II / DX9 Discrete / D900）。

本模拟器实现了真实的 16 字节 HID 协议报文收发（含 Modbus CRC-16、多帧设置快照、
0x1106 PEQ 预设上传流与实时 VU 电平帧），便于用户在未连接物理设备时预览界面与验证协议链路。
"""

from __future__ import annotations

import math
import struct
import threading
import time
from typing import Callable, List, Optional

from .constants import get_device_profile
from .hid_transport import HidDeviceInfo, TOPPING_VID
from .protocol import (
    CROSSFEED_CONV_CODES,
    CROSSFEED_SIMPLE_CODES,
    CROSSFEED_TYPE_CODES,
    Cmd,
    CmdGen2,
    D900_OUTPUT_CODES,
    DX5II_BT_MODE_CODES,
    DX5II_INPUT_CODES,
    DX5II_KNOB_CODES,
    DX5II_OUTPUT_CODES,
    DX9D_OUTPUT_CODES,
    E50II_BT_MODE_CODES,
    E50II_OUTPUT_CODES,
    FLAGSHIP_INPUT_CODES,
    HOME_PAGE_CODES,
    OutputBit,
    OutputFrameIndex,
    POWER_TRIGGER_CODES,
    ProtocolType,
    TOPPING_PID,
    WEB_FEATURE_NEXT,
    crc16_modbus,
    decode_balance,
    decode_frame,
    decode_gen2_balance_steps,
    dx5ii_volume_db_to_raw,
    dx5ii_volume_raw_to_db,
    d900_volume_db_to_raw,
    d900_volume_raw_to_db,
    e50ii_volume_db_to_raw,
    e50ii_volume_raw_to_db,
    encode_balance,
    encode_gen2_balance_steps,
    encode_gen2_report,
    encode_hid_report,
    encode_knob_action,
    encode_mute_word,
    encode_output_state_word,
    HidFrame,
)


def _pack_name_words(name: str, num_words: int = 8) -> List[int]:
    raw = name.encode("utf-8")[: num_words * 4].ljust(num_words * 4, b"\x00")
    return list(struct.unpack(f"<{num_words}I", raw))


def _build_dx1ii_vu_packet(seq: int, l_peak: int, r_peak: int, m_peak: int) -> bytes:
    flags = 0x80 | 0x01 | (0x01 << 2) | (0x01 << 4)
    flags2 = (0x01 if l_peak >= 63000 else 0) | (0x02 if r_peak >= 63000 else 0)
    fmt_byte = (6 << 4) | 2
    head = bytes([
        0x56, 0x55, 2, seq & 0xFF, flags, flags2,
        (l_peak >> 8) & 0xFF, l_peak & 0xFF,
        (r_peak >> 8) & 0xFF, r_peak & 0xFF,
        (m_peak >> 8) & 0xFF, m_peak & 0xFF,
        1, fmt_byte,
    ])
    crc = crc16_modbus(head)
    return b"\x00" + head + bytes([(crc >> 8) & 0xFF, crc & 0xFF])


class SimulatedHidTransport:
    """实现真实 16 字节 HID 线协议的内存模拟传输层。"""

    def __init__(
        self,
        family: str = "dx5ii",
        *,
        emit_vu: bool = True,
        on_report: Optional[Callable[[bytes], None]] = None,
        on_connect: Optional[Callable[[HidDeviceInfo], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._family = family if family in ("dx1ii", "dx5ii", "e50ii", "dx9d", "d900") else "dx5ii"
        self._emit_vu = emit_vu
        self._on_report = on_report
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect

        self._lock = threading.RLock()
        self._connected = False
        self._stop_event = threading.Event()
        self._vu_thread: Optional[threading.Thread] = None
        self._vu_seq = 0
        self._vu_subscribed = False

        self._init_model_state()

    def _init_model_state(self) -> None:
        prof = get_device_profile(self._family)
        self._device_info = HidDeviceInfo(
            path=f"sim://{self._family}",
            vid=TOPPING_VID,
            pid=TOPPING_PID,
            revision=0x0243 if self._family == "dx5ii" else 0x0324,
            product_name=prof.short_name,
            serial_number=f"SIM-{self._family.upper()}-202601",
            usage_page=0xFF00 if self._family == "dx1ii" else 0x0001,
            usage=0x0001 if self._family == "dx1ii" else 0x0000,
            input_report_length=16,
            output_report_length=16,
            device_family=self._family,
            location_id=0xCAFE0001,
        )

        # 共享可写内部寄存器状态
        self._powered = True
        self._muted = False
        self._opt_muted = False
        self._input_idx = 0
        self._output_mask = int(OutputBit.HP | OutputBit.LO)
        self._fixed_0db = False
        self._vol_linked = False
        self._control_target = "analog"
        self._peq_route = "analog"
        self._hp_vol = 820   # -17.0 dB
        self._lo_vol = 850   # -14.0 dB
        self._lo_hp_vol = 800
        self._opt_vol = 940
        self._vol_db = -24.5
        self._vol_step = 0   # 0=0.5dB, 1=1.0dB
        self._output_idx = 1 if self._family == "dx5ii" else (2 if self._family == "e50ii" else (1 if self._family == "d900" else 0))
        self._high_gain = 1
        self._output_level = 0  # 0=4V, 1=5V
        self._line_mode = 0     # 0=preamp, 1=dac
        self._pcm_filter = 2
        self._balance_steps = 0
        self._opt_balance_steps = 0
        self._opt_mode = 0
        self._polarity = 0
        self._brightness = 1    # 0-based (medium)
        self._screen_off = 30 if self._family != "dx1ii" else 2  # dx1ii index 2=30s
        self._auto_standby = 0  # dx1ii raw 0=5min; e50ii 5min
        self._display_mode = 0
        self._home_page = 1     # VU
        self._power_trigger = 0 # signal
        self._remote_en = 1
        self._remote_arrow = 0
        self._remote_mute = 2
        self._bt_mode = 1 if self._family == "dx5ii" else 0
        self._uac_mode = 1 if self._family != "e50ii" else 0
        self._knob_single = encode_knob_action("input") if self._family == "dx1ii" else 0
        self._knob_double = encode_knob_action("output") if self._family == "dx1ii" else 1
        self._crossfeed_type = 2  # off
        self._crossfeed_conv = 0  # c1
        self._crossfeed_simple = 0  # s1
        self._peq_enabled = True
        self._peq_slot = 0
        self._mic_vol = 68
        self._mic_muted = False
        self._mic_seq = 1
        self._cycle_masks = [1, 112, 7, 7, 255, 15, 7]

    @property
    def family(self) -> str:
        return self._family

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._connected

    @property
    def device_info(self) -> Optional[HidDeviceInfo]:
        return self._device_info

    def set_callbacks(
        self,
        on_report: Optional[Callable[[bytes], None]] = None,
        on_connect: Optional[Callable[[HidDeviceInfo], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._on_report = on_report
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect

    def start(self) -> None:
        with self._lock:
            if self._connected:
                return
            self._connected = True
            self._stop_event.clear()

        if self._on_connect:
            self._on_connect(self._device_info)

        if self._emit_vu:
            self._vu_thread = threading.Thread(
                target=self._vu_loop, name=f"sim-vu-{self._family}", daemon=True
            )
            self._vu_thread.start()

    def reconnect(self) -> None:
        self.close()
        self.start()

    def close(self) -> None:
        with self._lock:
            was_connected = self._connected
            self._connected = False
            self._stop_event.set()

        t = self._vu_thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.0)
        self._vu_thread = None

        if was_connected and self._on_disconnect:
            self._on_disconnect("demo_stopped")

    def _emit(self, report: bytes) -> None:
        cb = self._on_report
        if cb and self._connected and not self._stop_event.is_set():
            try:
                cb(report)
            except Exception:
                pass

    def _emit_dx1(self, cmd: int, data: int, proto: int = ProtocolType.WRITE_NACK, total: int = 1, cur: int = 1, crc: bool = False) -> None:
        self._emit(encode_hid_report(cmd, data, proto, total, cur, include_crc=crc))

    def _emit_gen2(self, cmd: int, data: int, proto: int = ProtocolType.WRITE_NACK, total: int = 1, cur: Optional[int] = None) -> None:
        self._emit(encode_gen2_report(cmd, data, proto, family=self._family, total_frame_len=total, cur_frame=cur))

    def send(self, report: bytes) -> bool:
        if not self.is_connected:
            return False
        frame = decode_frame(report)
        if not isinstance(frame, HidFrame):
            return True
        threading.Thread(target=self._handle_host_frame, args=(frame,), daemon=True).start()
        return True

    def _handle_host_frame(self, frame: HidFrame) -> None:
        with self._lock:
            if not self._connected:
                return
            if self._family == "dx1ii":
                self._handle_dx1ii_frame(frame)
            else:
                self._handle_gen2_frame(frame)

    # ------------------------------------------------------------------
    # DX1 II 真实帧协议仿真
    # ------------------------------------------------------------------

    def _emit_dx1ii_output_snapshot(self) -> None:
        state_word = encode_output_state_word(
            self._output_mask, self._fixed_0db, self._vol_linked, self._control_target, self._peq_route
        )
        words = [
            0x00000F02,
            state_word,
            self._hp_vol,
            self._lo_vol,
            self._lo_hp_vol,
            self._opt_vol,
            encode_mute_word(self._muted, self._opt_muted),
            0, 0, 0, 0, 0,
        ]
        for idx, w in enumerate(words, start=1):
            self._emit_dx1(Cmd.OUTPUT_STATE, w, ProtocolType.WRITE_NACK, 12, idx)

    def _emit_peq_upload(self) -> None:
        if self._family == "dx1ii":
            names = ["Harman 2019", "Warm Vocal", "Bass Boost"]
        elif self._family == "e50ii":
            names = ["Studio Flat", "Warm Tube", "Late Night"]
        else:
            names = ["Harman OE", "HD800S Fix", "Warm Vocal", "Bass +3dB", "Gaming FPS"]

        self._emit_dx1(Cmd.UPLOAD, len(names), ProtocolType.WRITE_NACK, 2, 0)
        self._emit_dx1(Cmd.UPLOAD, 0x5450445A, ProtocolType.WRITE_NACK, 2, 1)
        for name in names:
            words = _pack_name_words(name, 4) + [1, 0x02000000, 1, 0x02000000] + [0] * 70
            for idx, w in enumerate(words):
                self._emit_dx1(Cmd.UPLOAD, w, ProtocolType.WRITE_NACK, len(words), idx)

    def _handle_dx1ii_frame(self, f: HidFrame) -> None:
        cmd, data = f.cmd, f.data
        is_write = f.protocol_type in (ProtocolType.WRITE_NACK, ProtocolType.WRITE_ACK)

        if cmd == Cmd.CONNECT_STATE:
            self._emit_dx1(Cmd.HARDWARE_VERSION, 0x0600)
            self._emit_dx1(Cmd.SOFTWARE_VERSION, 0x0324)
            self._emit_dx1(Cmd.UAC_VERSIONS, 0x23241624)
            self._emit_dx1(Cmd.WEB_FEATURE_FLAG, WEB_FEATURE_NEXT)
            self._emit_dx1(Cmd.STATE, 1 if self._powered else 2)
            self._emit_dx1(Cmd.INPUT, self._input_idx)
            self._emit_dx1(Cmd.FILTER, self._pcm_filter)
            self._emit_dx1(Cmd.GAIN, self._high_gain)
            self._emit_dx1(Cmd.BRIGHTNESS, self._brightness)
            self._emit_dx1(Cmd.AUTO_SCREEN_OFF, self._screen_off)
            self._emit_dx1(Cmd.AUTO_STANDBY, self._auto_standby)
            self._emit_dx1(Cmd.DISPLAY_MODE, self._display_mode)
            self._emit_dx1(Cmd.OPT_INPUT_MODE, self._opt_mode)
            self._emit_dx1(Cmd.ANALOG_BALANCE, encode_balance(self._balance_steps))
            self._emit_dx1(Cmd.OPT_BALANCE, encode_balance(self._opt_balance_steps))
            self._emit_dx1(Cmd.REMOTE_DISABLE, 0 if self._remote_en else 1)
            self._emit_dx1(Cmd.REMOTE_ARROW, self._remote_arrow)
            self._emit_dx1(Cmd.REMOTE_MUTE, self._remote_mute)
            self._emit_dx1(Cmd.KNOB_SINGLE, self._knob_single)
            self._emit_dx1(Cmd.KNOB_DOUBLE, self._knob_double)
            self._emit_dx1(Cmd.KNOB_EVENT, 3, ProtocolType.READ_NACK)
            self._emit_dx1(Cmd.SAMPLING, 192000)
            self._emit_dx1(Cmd.USB_ACTIVE, 1)
            self._emit_dx1(Cmd.OPT_ACTIVE, 0)
            self._emit_dx1(Cmd.EQ_ENABLE_STATE, 0x00C7 if self._peq_enabled else 0x00C5)
            self._emit_dx1(Cmd.EQ_CURRENT_CONFIG, self._peq_slot)
            self._emit_dx1(Cmd.VU_CAPABILITIES, 0x0214033F, ProtocolType.WRITE_NACK, crc=True)
            self._emit_dx1ii_output_snapshot()
            for idx, w in enumerate(self._cycle_masks, start=1):
                self._emit_dx1(Cmd.CYCLE_RANGE, w, ProtocolType.WRITE_NACK, 7, idx)
            self._emit_peq_upload()
            return

        if cmd == Cmd.MIC_STATE:
            w0 = 0x0001007F
            opt_blk = 4096 if self._input_idx == 1 else 0
            w1 = (self._mic_vol & 0xFF) | (0x100 if self._mic_muted else 0) | 0x0E00 | opt_blk
            self._mic_seq += 1
            for idx, w in enumerate((w0, w1, self._mic_seq, self._mic_vol), start=1):
                self._emit_dx1(Cmd.MIC_STATE, w, ProtocolType.READ_NACK, 4, idx, crc=True)
        elif cmd == Cmd.MIC_VOLUME and is_write:
            self._mic_vol = max(0, min(100, data))
        elif cmd == Cmd.MIC_MUTE and is_write:
            self._mic_muted = (data == 1)
        elif cmd == Cmd.VU_CAPABILITIES:
            self._emit_dx1(Cmd.VU_CAPABILITIES, 0x0214033F, ProtocolType.WRITE_NACK, crc=True)
        elif cmd == Cmd.VU_SUBSCRIPTION and is_write:
            self._vu_subscribed = (data == 1)
            self._emit_dx1(Cmd.VU_SUBSCRIPTION, 1 if self._vu_subscribed else 0, ProtocolType.WRITE_NACK, crc=True)
        elif cmd == Cmd.OUTPUT_STATE:
            if not is_write:
                self._emit_dx1ii_output_snapshot()
            elif f.cur_frame == OutputFrameIndex.STATE:
                self._output_mask = data & 7
                self._fixed_0db = bool((data >> 3) & 1)
                self._vol_linked = bool((data >> 4) & 1)
                self._control_target = "opt" if ((data >> 5) & 1) else "analog"
                self._peq_route = {0: "analog", 1: "opt", 2: "both"}.get((data >> 6) & 3, "analog")
                self._emit_dx1ii_output_snapshot()
            elif f.cur_frame == OutputFrameIndex.HP_VOLUME:
                self._hp_vol = data
                self._emit_dx1(Cmd.OUTPUT_STATE, data, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.HP_VOLUME)
            elif f.cur_frame == OutputFrameIndex.LO_VOLUME:
                self._lo_vol = data
                self._emit_dx1(Cmd.OUTPUT_STATE, data, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.LO_VOLUME)
            elif f.cur_frame == OutputFrameIndex.LO_HP_VOLUME:
                self._lo_hp_vol = data
                self._emit_dx1(Cmd.OUTPUT_STATE, data, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.LO_HP_VOLUME)
            elif f.cur_frame == OutputFrameIndex.OPT_VOLUME:
                self._opt_vol = data
                self._emit_dx1(Cmd.OUTPUT_STATE, data, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.OPT_VOLUME)
            elif f.cur_frame == OutputFrameIndex.MUTE:
                self._muted = bool(data & 1)
                self._opt_muted = bool(data & 2)
                self._emit_dx1(Cmd.OUTPUT_STATE, data, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.MUTE)
        elif cmd == Cmd.CYCLE_RANGE:
            if is_write and 2 <= f.cur_frame <= 7:
                self._cycle_masks[f.cur_frame - 1] = data
            for idx, w in enumerate(self._cycle_masks, start=1):
                self._emit_dx1(Cmd.CYCLE_RANGE, w, ProtocolType.WRITE_NACK, 7, idx)
        elif cmd == Cmd.STATE and is_write:
            self._powered = (data == 1)
            self._emit_dx1(Cmd.STATE, 1 if self._powered else 2)
        elif cmd == Cmd.INPUT and is_write:
            self._input_idx = data & 1
            self._emit_dx1(Cmd.INPUT, self._input_idx)
        elif cmd == Cmd.GAIN and is_write:
            self._high_gain = data & 1
            self._emit_dx1(Cmd.GAIN, self._high_gain)
        elif cmd == Cmd.FILTER and is_write:
            self._pcm_filter = data & 7
            self._emit_dx1(Cmd.FILTER, self._pcm_filter)
        elif cmd == Cmd.ANALOG_BALANCE and is_write:
            b = decode_balance(data)
            if b is not None:
                self._balance_steps = b
            self._emit_dx1(Cmd.ANALOG_BALANCE, data)
        elif cmd == Cmd.OPT_BALANCE and is_write:
            b = decode_balance(data)
            if b is not None:
                self._opt_balance_steps = b
            self._emit_dx1(Cmd.OPT_BALANCE, data)
        elif cmd == Cmd.SWITCH_MCU_CONFIG and is_write:
            if data == 0xFFFFFFFF:
                self._peq_enabled = False
            else:
                self._peq_enabled = True
                self._peq_slot = max(0, min(2, data))
            self._emit_dx1(Cmd.EQ_ENABLE_STATE, 0x00C7 if self._peq_enabled else 0x00C5)
            self._emit_dx1(Cmd.EQ_CURRENT_CONFIG, self._peq_slot)
        elif cmd == Cmd.EQ_CURRENT_CONFIG and is_write:
            self._peq_enabled = True
            self._peq_slot = max(0, min(2, data))
            self._emit_dx1(Cmd.EQ_ENABLE_STATE, 0x00C7)
            self._emit_dx1(Cmd.EQ_CURRENT_CONFIG, self._peq_slot)
        elif cmd == Cmd.UPLOAD:
            self._emit_peq_upload()
        elif cmd == Cmd.FACTORY_RESET and is_write:
            self._emit_dx1(Cmd.STATE, 1)

    # ------------------------------------------------------------------
    # Gen2 (DX5 II / E50 II / DX9D / D900) 真实帧协议仿真
    # ------------------------------------------------------------------

    def _emit_gen2_settings(self) -> None:
        name_words = _pack_name_words(self._device_info.product_name, 8)
        step_str = "one_db" if self._vol_step else "half_db"
        bal_raw = encode_gen2_balance_steps(self._balance_steps)

        if self._family == "dx5ii":
            words = [0] * 52
            words[0] = 1 if self._powered else 0
            words[1:9] = name_words
            words[9] = dx5ii_volume_db_to_raw(self._vol_db, step_str)
            words[10] = 1 if self._muted else 0
            words[11] = self._input_idx
            words[12] = self._output_idx
            words[13] = self._high_gain
            words[14] = self._home_page
            words[15] = 0
            words[16] = self._power_trigger
            words[17] = bal_raw
            words[18] = self._pcm_filter
            words[19] = self._line_mode
            words[20] = self._bt_mode
            words[21] = 1
            words[22] = self._remote_en
            words[23] = self._knob_single & 0xF
            words[24] = self._uac_mode
            words[25] = self._brightness
            words[26] = 1
            words[27] = 6  # 192kHz
            words[28] = 1  # manual
            words[29] = self._opt_mode
            words[30] = 0x0F
            words[31] = 0x7F
            words[32] = self._vol_step
            words[33] = self._polarity
            words[42] = self._crossfeed_type
            words[43] = 2 if self._crossfeed_conv == 1 else 1
            words[44] = 1 << self._crossfeed_simple
            words[48] = self._screen_off if isinstance(self._screen_off, int) else 0
            words[51] = self._knob_double & 0xF
        elif self._family == "e50ii":
            words = [0] * 49
            words[0] = 1 if self._powered else 0
            words[1:9] = name_words
            words[9] = e50ii_volume_db_to_raw(self._vol_db)
            words[10] = 1 if self._muted else 0
            words[11] = self._input_idx
            words[12] = self._output_idx
            words[13] = 1 if self._peq_enabled else 0
            words[14] = self._peq_slot
            words[15] = self._bt_mode
            words[16] = 1
            words[18] = self._remote_en
            words[19] = self._uac_mode
            words[20] = self._brightness
            words[23] = self._pcm_filter
            words[25] = self._line_mode
            words[26] = 5
            words[27] = 6  # 192kHz
            words[29] = self._output_level
            words[33] = bal_raw
            words[34] = self._polarity
            words[35] = 30
            words[36] = self._display_mode
        elif self._family == "dx9d":
            words = [0] * 56
            words[0] = 1 if self._powered else 0
            words[1:9] = name_words
            words[9] = dx5ii_volume_db_to_raw(self._vol_db, step_str)
            words[10] = 1 if self._muted else 0
            words[11] = self._input_idx
            words[12] = self._output_idx
            words[13] = self._high_gain
            words[14] = self._home_page
            words[16] = self._power_trigger
            words[17] = bal_raw
            words[19] = self._line_mode
            words[20] = 1 if self._bt_mode != 0 else 0
            words[21] = 1
            words[22] = self._remote_en
            words[24] = self._uac_mode
            words[25] = self._brightness
            words[26] = 1
            words[27] = 8  # 384kHz
            words[28] = 1
            words[30] = 0xFF
            words[31] = 0x7FF
            words[32] = self._vol_step
            words[33] = self._polarity
            words[42] = self._crossfeed_type
            words[43] = self._crossfeed_conv
            words[44] = self._crossfeed_simple
            words[45] = 0x0210
            words[46] = 0x0135
            words[54] = 1 if self._peq_enabled else 0
            words[55] = self._peq_slot
        else:  # d900
            words = [0] * 51
            words[0] = 1 if self._powered else 0
            words[1:9] = name_words
            words[9] = d900_volume_db_to_raw(self._vol_db)
            words[10] = 1 if self._muted else 0
            words[11] = self._input_idx
            words[12] = self._output_idx
            words[13] = self._output_level
            words[14] = self._home_page
            words[16] = self._power_trigger
            words[17] = bal_raw
            words[18] = 2
            words[19] = self._uac_mode
            words[20] = 1 if self._bt_mode != 0 else 0
            words[21] = 1
            words[22] = self._remote_en
            words[24] = self._brightness
            words[25] = 1
            words[26] = 11  # DSD64
            words[27] = 1
            words[28] = 0xFF
            words[29] = 0x07
            words[30] = self._vol_step
            words[31] = self._polarity
            words[43] = self._crossfeed_type
            words[44] = self._crossfeed_conv
            words[45] = self._crossfeed_simple
            words[47] = 1 if self._peq_enabled else 0
            words[48] = self._peq_slot
            words[49] = 0x0120
            words[50] = 0x0215

        base = 1 if self._family == "e50ii" else 0
        for idx, w in enumerate(words):
            self._emit_gen2(CmdGen2.GET_SETTINGS, w, ProtocolType.WRITE_NACK, total=len(words), cur=base + idx)

    def _handle_gen2_frame(self, f: HidFrame) -> None:
        cmd, data = f.cmd, f.data
        is_write = f.protocol_type in (ProtocolType.WRITE_NACK, ProtocolType.WRITE_ACK)

        if cmd in (Cmd.CONNECT_STATE, CmdGen2.GET_SETTINGS):
            self._emit_gen2(Cmd.HARDWARE_VERSION, 0x0150)
            fw = {"dx5ii": 0x0243, "e50ii": 0x0118, "dx9d": 0x0135, "d900": 0x0120}.get(self._family, 0x0200)
            self._emit_gen2(Cmd.SOFTWARE_VERSION, fw)
            self._emit_gen2_settings()
            if self._family == "dx5ii":
                self._emit_gen2(CmdGen2.PEQ_STATE, 1 if self._peq_enabled else 0)
                self._emit_gen2(Cmd.EQ_CURRENT_CONFIG, self._peq_slot)
            self._emit_peq_upload()
            return

        if cmd == Cmd.UPLOAD:
            self._emit_peq_upload()
        elif cmd == CmdGen2.GET_SAMPLING:
            code = 11 if self._family == "d900" else (8 if self._family == "dx9d" else 6)
            self._emit_gen2(CmdGen2.GET_SAMPLING, code)
        elif cmd == CmdGen2.POWER_ON and is_write:
            self._powered = (data != 0)
            self._emit_gen2(CmdGen2.POWER_ON, 1 if self._powered else 0)
        elif cmd == CmdGen2.VOLUME and is_write:
            step_str = "one_db" if self._vol_step else "half_db"
            if self._family == "e50ii":
                self._vol_db = e50ii_volume_raw_to_db(data)
            elif self._family == "d900":
                self._vol_db = d900_volume_raw_to_db(data)
            else:
                self._vol_db = dx5ii_volume_raw_to_db(data, step_str)
            self._emit_gen2(CmdGen2.VOLUME, data)
        elif cmd == CmdGen2.MUTE and is_write:
            self._muted = (data != 0)
            self._emit_gen2(CmdGen2.MUTE, 1 if self._muted else 0)
        elif cmd == CmdGen2.INPUT_TYPE and is_write:
            self._input_idx = data
            self._emit_gen2(CmdGen2.INPUT_TYPE, data)
        elif cmd == CmdGen2.OUTPUT_TYPE and is_write:
            self._output_idx = data
            self._emit_gen2(CmdGen2.OUTPUT_TYPE, data)
        elif cmd == CmdGen2.HEADPHONE_GAIN and is_write:
            if self._family in ("e50ii", "d900"):
                self._output_level = data & 1
            else:
                self._high_gain = data & 1
            self._emit_gen2(CmdGen2.HEADPHONE_GAIN, data)
        elif cmd == CmdGen2.LINE_MODE and is_write:
            self._line_mode = data & 1
            self._emit_gen2(CmdGen2.LINE_MODE, data)
        elif cmd == CmdGen2.PCM_FILTER and is_write:
            self._pcm_filter = data & 7
            self._emit_gen2(CmdGen2.PCM_FILTER, data)
        elif cmd == CmdGen2.BALANCE and is_write and self._family != "e50ii":
            self._balance_steps = decode_gen2_balance_steps(data)
            self._emit_gen2(CmdGen2.BALANCE, data)
        elif cmd == CmdGen2.MULTIFUNCTION_KEY and is_write and self._family == "e50ii":
            self._balance_steps = decode_gen2_balance_steps(data)
            self._emit_gen2(CmdGen2.MULTIFUNCTION_KEY, data)
        elif cmd == CmdGen2.SCREEN_BRIGHTNESS and is_write:
            self._brightness = data
            self._emit_gen2(CmdGen2.SCREEN_BRIGHTNESS, data)
        elif cmd == CmdGen2.REMOTE and is_write:
            self._remote_en = data & 1
            self._emit_gen2(CmdGen2.REMOTE, data)
        elif cmd == CmdGen2.POLARITY and is_write and self._family != "e50ii":
            self._polarity = data & 1
            self._emit_gen2(CmdGen2.POLARITY, data)
        elif cmd == CmdGen2.LANGUAGE and is_write and self._family == "e50ii":
            self._polarity = data & 1
            self._emit_gen2(CmdGen2.LANGUAGE, data)
        elif cmd == CmdGen2.VOLUME_STEP and is_write:
            self._vol_step = data & 1
            self._emit_gen2(CmdGen2.VOLUME_STEP, data)
        elif cmd == CmdGen2.POWER_TRIGGER and is_write:
            self._power_trigger = data
            self._emit_gen2(CmdGen2.POWER_TRIGGER, data)
        elif cmd == CmdGen2.HOME_PAGE and is_write:
            if self._family == "e50ii":
                self._bt_mode = data
            else:
                self._home_page = data
            self._emit_gen2(CmdGen2.HOME_PAGE, data)
        elif cmd == CmdGen2.AUDIO_BLUETOOTH and is_write:
            self._bt_mode = data
            self._emit_gen2(CmdGen2.AUDIO_BLUETOOTH, data)
        elif cmd == CmdGen2.UAC_MODE and is_write:
            self._uac_mode = data
            self._emit_gen2(CmdGen2.UAC_MODE, data)
        elif cmd == CmdGen2.SPDIF_MODE and is_write:
            self._opt_mode = data & 1
            self._emit_gen2(CmdGen2.SPDIF_MODE, data)
        elif cmd == CmdGen2.CROSSFEED_TYPE and is_write:
            self._crossfeed_type = data
            self._emit_gen2(CmdGen2.CROSSFEED_TYPE, data)
        elif cmd == CmdGen2.CROSSFEED_CONV and is_write:
            self._crossfeed_conv = data
            self._emit_gen2(CmdGen2.CROSSFEED_CONV, data)
        elif cmd == CmdGen2.CROSSFEED_SIMPLE and is_write:
            self._crossfeed_simple = data
            self._emit_gen2(CmdGen2.CROSSFEED_SIMPLE, data)
        elif cmd == CmdGen2.PEQ_STATE and is_write:
            self._peq_enabled = (data != 0)
            self._emit_gen2(CmdGen2.PEQ_STATE, 1 if self._peq_enabled else 0)
        elif cmd == Cmd.SWITCH_MCU_CONFIG and is_write:
            if data == 0xFFFFFFFF:
                self._peq_enabled = False
                self._emit_gen2(CmdGen2.PEQ_STATE, 0)
            else:
                self._peq_enabled = True
                self._peq_slot = data
                self._emit_gen2(CmdGen2.PEQ_STATE, 1)
                self._emit_gen2(Cmd.EQ_CURRENT_CONFIG, data)
        elif cmd in (Cmd.EQ_CURRENT_CONFIG, CmdGen2.D900_PEQ_INDEX) and is_write:
            self._peq_enabled = True
            self._peq_slot = data
            self._emit_gen2(cmd, data)
        elif cmd in (CmdGen2.CALL_C1, CmdGen2.CALL_C2) and is_write:
            self._emit_gen2_settings()
        elif cmd == CmdGen2.FACTORY_RESET and is_write:
            self._init_model_state()
            self._emit_gen2_settings()

    def _vu_loop(self) -> None:
        t0 = time.monotonic()
        while not self._stop_event.wait(0.05):
            with self._lock:
                if not self._connected or not self._powered:
                    continue
                if self._family == "dx1ii" and not self._vu_subscribed:
                    continue
                dt = time.monotonic() - t0
                if self._muted:
                    l_norm = r_norm = 0.0
                else:
                    l_norm = 0.42 + 0.34 * abs(math.sin(dt * 3.1)) + 0.14 * abs(math.sin(dt * 7.7))
                    r_norm = 0.40 + 0.33 * abs(math.sin(dt * 2.9 + 0.6)) + 0.15 * abs(math.cos(dt * 6.9))
                m_norm = 0.0 if (self._mic_muted or self._input_idx == 1) else (0.18 + 0.25 * abs(math.sin(dt * 2.2)))

                if self._family == "dx1ii":
                    self._vu_seq = (self._vu_seq + 1) & 0xFF
                    l_pk = int(65535 * (10.0 ** ((l_norm * 60.0 - 60.0) / 20.0))) if l_norm > 0.01 else 0
                    r_pk = int(65535 * (10.0 ** ((r_norm * 60.0 - 60.0) / 20.0))) if r_norm > 0.01 else 0
                    m_pk = int(65535 * (10.0 ** ((m_norm * 60.0 - 60.0) / 20.0))) if m_norm > 0.01 else 0
                    self._emit(_build_dx1ii_vu_packet(self._vu_seq, l_pk, r_pk, m_pk))
                else:
                    l_db = int(round(-60.0 + l_norm * 60.0))
                    r_db = int(round(-60.0 + r_norm * 60.0))
                    w0 = struct.unpack("<I", struct.pack("<hh", l_db, r_db))[0]
                    w1 = struct.unpack("<I", struct.pack("<HH", int(l_norm * 100), int(r_norm * 100)))[0]
                    vu_cmd = CmdGen2.E50II_VU if self._family == "e50ii" else CmdGen2.VU_DATA
                    self._emit_gen2(vu_cmd, w0, ProtocolType.WRITE_NACK, total=2, cur=0)
                    self._emit_gen2(vu_cmd, w1, ProtocolType.WRITE_NACK, total=2, cur=1)
