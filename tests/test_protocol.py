"""Topping DX1 II 协议编解码、状态模型、多帧拼包与控制器单元测试。

注：所有测试均使用纯内存 Mock Transport，绝不向真实硬件发送任何写入或配置修改命令。
"""

from __future__ import annotations

import struct
import unittest
from typing import Callable, List, Optional

from dx1ii_helper.controller import Dx1iiController
from dx1ii_helper.device_state import DeviceState, VuSnapshot
from dx1ii_helper.hid_transport import HidDeviceInfo
from dx1ii_helper.protocol import (
    Cmd,
    CycleRangeAssembler,
    HidFrame,
    MicStateAssembler,
    OutputBit,
    OutputFrameIndex,
    OutputStateAssembler,
    PeqUploadAssembler,
    ProtocolType,
    VOLUME_RAW_MAX,
    VOLUME_RAW_MIN,
    WEB_FEATURE_LEGACY,
    WEB_FEATURE_NEXT,
    build_cycle_write_report,
    build_output_write_report,
    crc16_modbus,
    decode_auto_screen_off,
    decode_auto_standby,
    decode_balance,
    decode_bcd_version,
    decode_device_ui_state,
    decode_eq_enable_state,
    decode_frame,
    decode_knob_action,
    decode_peq_config_words,
    decode_sampling,
    decode_uac_versions,
    decode_vu_frame,
    encode_auto_screen_off,
    encode_auto_standby,
    encode_balance,
    encode_hid_report,
    encode_knob_action,
    encode_mute_word,
    encode_output_state_word,
    encode_shifted_frame,
    format_sample_rate,
    format_volume_db,
    is_valid_output_mask,
    is_vu_capabilities_supported,
    is_zero_frame,
    normalize_volume_raw,
    step_volume_raw,
    volume_db_to_raw,
    volume_raw_to_db,
    vu_peak_to_height,
)


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, delta: float) -> None:
        self.now += delta


class MockHidTransport:
    """零硬件依赖的内存模拟 HID 传输层。"""

    def __init__(self) -> None:
        self.is_connected = False
        self.device_info: Optional[HidDeviceInfo] = None
        self.sent_reports: List[bytes] = []
        self._on_report: Optional[Callable[[bytes], None]] = None
        self._on_connect: Optional[Callable[[HidDeviceInfo], None]] = None
        self._on_disconnect: Optional[Callable[[str], None]] = None
        self.started = False
        self.closed = False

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
        self.started = True

    def close(self) -> None:
        self.closed = True
        self.is_connected = False

    def reconnect(self) -> None:
        if self.is_connected:
            self.simulate_disconnect("manual_reconnect")
        self.simulate_connect()

    def send(self, report: bytes) -> bool:
        if not self.is_connected:
            return False
        self.sent_reports.append(report)
        return True

    def simulate_connect(self, info: Optional[HidDeviceInfo] = None) -> None:
        self.device_info = info or HidDeviceInfo(
            path="mock://dx1ii",
            vid=0x152A,
            pid=0x8750,
            revision=0x0324,
            product_name="DX1 II",
            serial_number="TEST-SERIAL-001",
            usage_page=0xFF00,
            usage=0x0001,
            input_report_length=17,
            output_report_length=17,
        )
        self.is_connected = True
        if self._on_connect:
            self._on_connect(self.device_info)

    def simulate_disconnect(self, reason: str = "unplugged") -> None:
        self.is_connected = False
        if self._on_disconnect:
            self._on_disconnect(reason)

    def inject_frame(
        self,
        cmd: int,
        data: int = 0,
        protocol_type: int = ProtocolType.WRITE_NACK,
        total_frame_len: int = 1,
        cur_frame: int = 1,
        include_crc: bool = False,
    ) -> None:
        rep = encode_hid_report(
            cmd=cmd,
            data=data,
            protocol_type=protocol_type,
            total_frame_len=total_frame_len,
            cur_frame=cur_frame,
            include_crc=include_crc,
        )
        if self._on_report:
            self._on_report(rep)

    def inject_raw(self, raw: bytes) -> None:
        if self._on_report:
            self._on_report(raw)

    def decoded_sent(self) -> List[HidFrame]:
        out: List[HidFrame] = []
        for rep in self.sent_reports:
            f = decode_frame(rep)
            if isinstance(f, HidFrame):
                out.append(f)
        return out


def _build_vu_report(
    seq: int = 1,
    flags: int = 0x80 | 0x01 | (0x01 << 2) | (0x01 << 4),  # subscribed, analog, all 3 active
    flags2: int = 0x00,
    peak_l: int = 32768,
    peak_r: int = 16384,
    peak_m: int = 8192,
    context: int = 1,
    fmt_byte: int = (6 << 4) | 2,  # playback=192kHz (6), mic=48kHz (2)
) -> bytes:
    head = bytes([
        0x56, 0x55, 2, seq & 0xFF, flags & 0xFF, flags2 & 0xFF,
        (peak_l >> 8) & 0xFF, peak_l & 0xFF,
        (peak_r >> 8) & 0xFF, peak_r & 0xFF,
        (peak_m >> 8) & 0xFF, peak_m & 0xFF,
        context & 0xFF, fmt_byte & 0xFF,
    ])
    crc = crc16_modbus(head)
    return b"\x00" + head + bytes([(crc >> 8) & 0xFF, crc & 0xFF])


class TestFrameAndCrcCodec(unittest.TestCase):
    def test_zero_frame_filtered(self) -> None:
        self.assertTrue(is_zero_frame(b"\x00" * 17))
        self.assertTrue(is_zero_frame(b"\x00" * 16))
        self.assertIsNone(decode_frame(b"\x00" * 17))
        self.assertIsNone(decode_frame(b"\x00" * 16))

    def test_shifted_frame_roundtrip_without_crc(self) -> None:
        rep = encode_hid_report(Cmd.STATE, 1, ProtocolType.WRITE_NACK, include_crc=False)
        self.assertEqual(len(rep), 17)
        self.assertEqual(rep[0], 0x00)
        self.assertEqual(rep[1:3], b"\x22\x33")
        self.assertEqual(rep[14:16], b"\x66\x77")
        self.assertEqual(rep[16], 0x00)

        frame = decode_frame(rep)
        self.assertIsInstance(frame, HidFrame)
        assert isinstance(frame, HidFrame)
        self.assertEqual(frame.cmd, Cmd.STATE)
        self.assertEqual(frame.data, 1)
        self.assertEqual(frame.protocol_type, ProtocolType.WRITE_NACK)
        self.assertEqual(frame.total_frame_len, 1)
        self.assertEqual(frame.cur_frame, 1)

    def test_shifted_frame_roundtrip_with_crc(self) -> None:
        rep = encode_hid_report(Cmd.MIC_STATE, 0x0001007F, ProtocolType.READ_NACK, 4, 1, include_crc=True)
        frame = decode_frame(rep)
        self.assertIsInstance(frame, HidFrame)
        assert isinstance(frame, HidFrame)
        self.assertTrue(frame.crc_valid)
        self.assertEqual(frame.cmd, Cmd.MIC_STATE)
        self.assertEqual(frame.data, 0x0001007F)
        self.assertEqual(frame.total_frame_len, 4)
        self.assertEqual(frame.cur_frame, 1)

        # 篡改数据字节后 CRC 校验必须失败
        bad = bytearray(rep)
        bad[10] ^= 0x01
        bad_frame = decode_frame(bytes(bad))
        self.assertIsInstance(bad_frame, HidFrame)
        assert isinstance(bad_frame, HidFrame)
        self.assertFalse(bad_frame.crc_valid)

    def test_negative_one_encoding_for_peq_off(self) -> None:
        rep = encode_hid_report(Cmd.SWITCH_MCU_CONFIG, -1, ProtocolType.WRITE_NACK)
        frame = decode_frame(rep)
        assert isinstance(frame, HidFrame)
        self.assertEqual(frame.data, 0xFFFFFFFF)

    def test_vu_frame_decode_and_crc(self) -> None:
        rep = _build_vu_report(seq=42, flags2=0x01 | 0x10, peak_l=65535, peak_r=32768, peak_m=0)
        vu = decode_frame(rep)
        self.assertIsNotNone(vu)
        self.assertEqual(vu.sequence, 42)
        self.assertTrue(vu.subscribed)
        self.assertEqual(vu.source, "analog")
        self.assertAlmostEqual(vu.channels[0].height, 1.0, places=4)
        self.assertTrue(vu.channels[0].overload)
        self.assertFalse(vu.channels[0].muted)
        self.assertAlmostEqual(vu.channels[1].height, vu_peak_to_height(32768), places=4)
        self.assertAlmostEqual(vu.channels[1].db, -6.02, delta=0.05)
        self.assertEqual(vu.channels[2].height, 0.0)
        self.assertTrue(vu.channels[2].muted)

        # 破坏 CRC 必须返回 None
        corrupted = bytearray(rep[1:])
        corrupted[-1] ^= 0xFF
        self.assertIsNone(decode_vu_frame(bytes(corrupted)))


class TestVolumeAndFieldCodecs(unittest.TestCase):
    def test_volume_module_34106_exact_mapping(self) -> None:
        # 边界与关键点
        self.assertEqual(normalize_volume_raw(-10), 0)
        self.assertEqual(normalize_volume_raw(0), 0)
        self.assertEqual(normalize_volume_raw(890), 890)
        self.assertEqual(normalize_volume_raw(892), 890)
        self.assertEqual(normalize_volume_raw(894), 890)
        self.assertEqual(normalize_volume_raw(895), 895)
        self.assertEqual(normalize_volume_raw(940), 940)
        self.assertEqual(normalize_volume_raw(990), 990)
        self.assertEqual(normalize_volume_raw(1200), 990)

        self.assertEqual(volume_raw_to_db(0), -99.0)
        self.assertEqual(volume_raw_to_db(670), -32.0)
        self.assertEqual(volume_raw_to_db(890), -10.0)
        self.assertEqual(volume_raw_to_db(895), -9.5)
        self.assertEqual(volume_raw_to_db(940), -5.0)
        self.assertEqual(volume_raw_to_db(990), 0.0)

        self.assertEqual(volume_db_to_raw(-99.0), 0)
        self.assertEqual(volume_db_to_raw(-32.0), 670)
        self.assertEqual(volume_db_to_raw(-10.0), 890)
        self.assertEqual(volume_db_to_raw(-9.5), 895)
        self.assertEqual(volume_db_to_raw(-5.0), 940)
        self.assertEqual(volume_db_to_raw(0.0), 990)

        self.assertEqual(format_volume_db(0), "-99 dB")
        self.assertEqual(format_volume_db(890), "-10 dB")
        self.assertEqual(format_volume_db(895), "-9.5 dB")
        self.assertEqual(format_volume_db(940), "-5.0 dB")
        self.assertEqual(format_volume_db(990), "0 dB")
        self.assertEqual(format_volume_db(940, include_unit=False), "-5.0")

    def test_step_volume_across_10db_boundary(self) -> None:
        self.assertEqual(step_volume_raw(880, +1), 890)  # -11 -> -10 (1dB)
        self.assertEqual(step_volume_raw(890, +1), 895)  # -10 -> -9.5 (0.5dB)
        self.assertEqual(step_volume_raw(895, -1), 890)  # -9.5 -> -10 (0.5dB)
        self.assertEqual(step_volume_raw(890, -1), 880)  # -10 -> -11 (1dB)
        self.assertEqual(step_volume_raw(880, +3), 900)  # -11 -> -10 -> -9.5 -> -9.0
        self.assertEqual(step_volume_raw(990, +1), 990)
        self.assertEqual(step_volume_raw(0, -1), 0)

    def test_balance_codec(self) -> None:
        for v in range(-19, 20):
            encoded = encode_balance(v)
            self.assertEqual(decode_balance(encoded), v)
        self.assertEqual(encode_balance(0), 0)
        self.assertEqual(encode_balance(-1), 1)
        self.assertEqual(encode_balance(-19), 19)
        self.assertEqual(encode_balance(1), 20)
        self.assertEqual(encode_balance(19), 38)
        self.assertIsNone(decode_balance(39))

    def test_versions_sampling_and_misc_codecs(self) -> None:
        self.assertEqual(decode_bcd_version(0x0600), "6.00")
        self.assertEqual(decode_bcd_version(0x0324), "3.24")
        self.assertIsNone(decode_bcd_version(0x03AF))
        self.assertEqual(decode_uac_versions(0x23241624), ("16.24", "23.24"))

        self.assertEqual(decode_sampling(192000), (192000, "PCM"))
        self.assertEqual(decode_sampling(2822400), (2822400, "DSD"))
        self.assertEqual(decode_sampling(0), (None, None))
        self.assertEqual(format_sample_rate(192000, "PCM"), "PCM 192kHz")
        self.assertEqual(format_sample_rate(44100, "PCM"), "PCM 44.1kHz")
        self.assertEqual(format_sample_rate(2822400, "DSD"), "DSD64")
        self.assertEqual(format_sample_rate(None, None), "未锁定")

        for v in (5, 10, 30, 60, "off"):
            self.assertEqual(decode_auto_screen_off(encode_auto_screen_off(v)), v)
        for v in (1, 5, 10, "off"):
            self.assertEqual(decode_auto_standby(encode_auto_standby(v)), v)

        raw_knob = encode_knob_action("mediaPlayPause")
        self.assertEqual(raw_knob, 0x000B0000)
        self.assertEqual(decode_knob_action(raw_knob), ("mediaPlayPause", 0))
        self.assertEqual(decode_device_ui_state(1), "working")
        self.assertEqual(decode_device_ui_state(2), "standby")
        self.assertTrue(decode_eq_enable_state(0x00C7))
        self.assertFalse(decode_eq_enable_state(0x00C5))  # bit2=1, bit1=0
        self.assertTrue(is_vu_capabilities_supported(0x0214033F))
        self.assertFalse(is_vu_capabilities_supported(0x0114033F))
        self.assertFalse(is_valid_output_mask(0, False))
        self.assertFalse(is_valid_output_mask(int(OutputBit.HP), True))
        self.assertTrue(is_valid_output_mask(int(OutputBit.LO | OutputBit.OPT), True))


class TestAssemblers(unittest.TestCase):
    def test_output_state_12_frame_assembly_and_incremental(self) -> None:
        asm = OutputStateAssembler()
        words = [
            0x00000F02,  # ver=2, cap=15
            encode_output_state_word(int(OutputBit.HP | OutputBit.OPT), False, True, "analog", "both"),
            940,         # hp
            890,         # lo
            700,         # loHp
            990,         # opt
            encode_mute_word(False, True),
            0, 0, 0, 0, 0,
        ]
        result = None
        for idx, w in enumerate(words, start=1):
            snap, incr = asm.ingest(HidFrame(Cmd.OUTPUT_STATE, w, ProtocolType.WRITE_NACK, 12, idx))
            self.assertIsNone(incr)
            if idx < 12:
                self.assertIsNone(snap)
            else:
                result = snap

        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.output_mask, int(OutputBit.HP | OutputBit.OPT))
        self.assertTrue(result.volume_linked)
        self.assertEqual(result.peq_route, "both")
        self.assertEqual(result.hp_volume, 940)
        self.assertEqual(result.opt_volume, 990)
        self.assertFalse(result.analog_muted)
        self.assertTrue(result.opt_muted)

        # 单帧增量音量推送
        snap2, incr2 = asm.ingest(
            HidFrame(Cmd.OUTPUT_STATE, 945, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.HP_VOLUME)
        )
        self.assertIsNone(snap2)
        self.assertEqual(incr2, {"hp_volume": 945})

    def test_cycle_range_7_frame_assembly(self) -> None:
        asm = CycleRangeAssembler()
        words = [0x0001, 112, 7, 7, 255, 15, 7]
        out = None
        for idx, w in enumerate(words, start=1):
            out = asm.ingest(HidFrame(Cmd.CYCLE_RANGE, w, ProtocolType.WRITE_NACK, 7, idx))
        self.assertIsNotNone(out)
        assert out is not None
        self.assertEqual(out.output, 112)
        self.assertEqual(out.filter, 255)
        self.assertEqual(out.eq, 15)

        rep = build_cycle_write_report("fixedOutput", 5)
        f = decode_frame(rep)
        assert isinstance(f, HidFrame)
        self.assertEqual(f.cmd, Cmd.CYCLE_RANGE)
        self.assertEqual(f.total_frame_len, 7)
        self.assertEqual(f.cur_frame, 3)
        self.assertEqual(f.data, 5)

    def test_mic_state_4_frame_assembly_with_crc_and_timeout(self) -> None:
        clock = FakeClock(10.0)
        asm = MicStateAssembler(clock=clock)
        words = [0x0001007F, 0x00010E3F, 3, 63]
        out = None
        for idx, w in enumerate(words, start=1):
            out = asm.ingest(
                HidFrame(Cmd.MIC_STATE, w, ProtocolType.READ_NACK, 4, idx, crc_valid=True)
            )
        self.assertIsNotNone(out)
        assert out is not None
        self.assertTrue(out.supported)
        self.assertEqual(out.volume, 63)
        self.assertFalse(out.muted)
        self.assertTrue(out.gain_ready)
        self.assertFalse(out.opt_input_blocked)
        self.assertEqual(out.sequence, 3)

        # CRC 失败的帧必须被忽略
        self.assertIsNone(
            asm.ingest(HidFrame(Cmd.MIC_STATE, words[0], ProtocolType.READ_NACK, 4, 1, crc_valid=False))
        )

        # 超过 1 秒超时窗口应重置
        asm.ingest(HidFrame(Cmd.MIC_STATE, words[0], ProtocolType.READ_NACK, 4, 1, crc_valid=True))
        clock.advance(1.2)
        self.assertIsNone(
            asm.ingest(HidFrame(Cmd.MIC_STATE, words[1], ProtocolType.READ_NACK, 4, 2, crc_valid=True))
        )

    def test_peq_upload_3_configs_name_decoding(self) -> None:
        asm = PeqUploadAssembler()
        # 构造 3 组配置（模拟实机 78 字格式）
        names = ["GPT HE400SE", "Sound Pro", "Dynamic"]
        asm.ingest(HidFrame(Cmd.UPLOAD, 3, ProtocolType.WRITE_NACK, 2, 0))
        asm.ingest(HidFrame(Cmd.UPLOAD, 0x5450445A, ProtocolType.WRITE_NACK, 2, 1))

        configs = None
        for name in names:
            raw_name = name.encode("utf-8").ljust(16, b"\x00")
            words = list(struct.unpack("<4I", raw_name)) + [1, 0x02000000, 1, 0x02000000] + [0] * 70
            self.assertEqual(len(words), 78)
            for idx, w in enumerate(words):
                configs = asm.ingest(HidFrame(Cmd.UPLOAD, w, ProtocolType.WRITE_NACK, 78, idx))

        self.assertIsNotNone(configs)
        assert configs is not None
        self.assertEqual([c.name for c in configs], names)
        single = decode_peq_config_words(list(struct.unpack("<4I", b"TestEQ\x00".ljust(16, b"\x00"))) + [0] * 70)
        assert single is not None
        self.assertEqual(single.name, "TestEQ")


class TestControllerBehavior(unittest.TestCase):
    def _make_connected_controller(self) -> tuple[Dx1iiController, MockHidTransport, FakeClock]:
        clock = FakeClock(1000.0)
        transport = MockHidTransport()
        ctrl = Dx1iiController(transport=transport, handshake_delay=0.0, clock=clock)
        transport.simulate_connect()
        # 模拟实机推送核心状态
        transport.inject_frame(Cmd.HARDWARE_VERSION, 0x0600)
        transport.inject_frame(Cmd.SOFTWARE_VERSION, 0x0324)
        transport.inject_frame(Cmd.UAC_VERSIONS, 0x23241624)
        transport.inject_frame(Cmd.WEB_FEATURE_FLAG, WEB_FEATURE_NEXT)
        transport.inject_frame(Cmd.STATE, 1)
        transport.inject_frame(Cmd.INPUT, 0)
        transport.inject_frame(Cmd.FILTER, 2)
        transport.inject_frame(Cmd.GAIN, 1)
        transport.inject_frame(Cmd.BRIGHTNESS, 1)
        transport.inject_frame(Cmd.AUTO_SCREEN_OFF, 4)
        transport.inject_frame(Cmd.AUTO_STANDBY, 0)
        transport.inject_frame(Cmd.SAMPLING, 192000)
        transport.inject_frame(Cmd.USB_ACTIVE, 1)
        transport.inject_frame(Cmd.OPT_ACTIVE, 0)
        transport.inject_frame(Cmd.EQ_ENABLE_STATE, 0x00C7)
        transport.inject_frame(Cmd.EQ_CURRENT_CONFIG, 0)
        transport.inject_frame(Cmd.VU_CAPABILITIES, 0x0214033F, ProtocolType.WRITE_NACK, include_crc=True)

        out_words = [0x0F02, 0x0002, 940, 940, 20, 990, 0, 0, 0, 0, 0, 0]
        for idx, w in enumerate(out_words, start=1):
            transport.inject_frame(Cmd.OUTPUT_STATE, w, ProtocolType.WRITE_NACK, 12, idx)
        cyc_words = [1, 112, 7, 7, 255, 15, 7]
        for idx, w in enumerate(cyc_words, start=1):
            transport.inject_frame(Cmd.CYCLE_RANGE, w, ProtocolType.WRITE_NACK, 7, idx)
        mic_words = [0x0001007F, 0x00010E3F, 3, 63]
        for idx, w in enumerate(mic_words, start=1):
            transport.inject_frame(Cmd.MIC_STATE, w, ProtocolType.READ_NACK, 4, idx, include_crc=True)

        transport.sent_reports.clear()
        return ctrl, transport, clock

    def test_handshake_sync_state(self) -> None:
        ctrl, _, _ = self._make_connected_controller()
        st = ctrl.state
        self.assertTrue(st.connected)
        self.assertEqual(st.sync_status, "ready")
        self.assertEqual(st.protocol_mode, "next")
        self.assertEqual(st.hardware_version, "6.00")
        self.assertEqual(st.software_version, "3.24")
        self.assertEqual(st.uac1_version, "16.24")
        self.assertEqual(st.uac2_version, "23.24")
        self.assertEqual(st.sample_rate_text, "PCM 192kHz")
        self.assertEqual(st.output_mask, int(OutputBit.HP))
        self.assertEqual(st.main_volume_raw, 940)
        self.assertEqual(st.main_volume_text, "-5.0 dB")
        self.assertEqual(st.eq_index, 1)
        self.assertEqual(st.brightness, 2)
        self.assertEqual(st.auto_standby, 5)
        self.assertEqual(st.auto_screen_off, "off")
        self.assertTrue(st.high_gain)
        self.assertTrue(st.mic.can_control)
        self.assertEqual(st.mic.volume, 63)
        self.assertTrue(st.vu.supported)

    def test_volume_throttle_and_1200ms_echo_guard(self) -> None:
        ctrl, transport, clock = self._make_connected_controller()

        # 第一次拖拽立即发送
        self.assertTrue(ctrl.set_main_volume_raw(945))
        self.assertEqual(ctrl.state.hp_volume, 945)
        self.assertEqual(len(transport.sent_reports), 1)

        # 20ms 内连续快速拖拽只更新本地乐观状态，被节流合并
        clock.advance(0.02)
        ctrl.set_main_volume_raw(950)
        clock.advance(0.02)
        ctrl.set_main_volume_raw(955)
        self.assertEqual(ctrl.state.hp_volume, 955)
        self.assertEqual(len(transport.sent_reports), 1)

        # 此时设备回显旧值 945，必须被 1200ms 保护窗口拦住，不能导致滑块回弹！
        transport.inject_frame(Cmd.OUTPUT_STATE, 945, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.HP_VOLUME)
        self.assertEqual(ctrl.state.hp_volume, 955)

        # 超过 70ms 节流周期后 tick 冲刷最新值 955
        clock.advance(0.05)
        ctrl._tick_once()
        self.assertEqual(len(transport.sent_reports), 2)
        last_sent = transport.decoded_sent()[-1]
        self.assertEqual(last_sent.cmd, Cmd.OUTPUT_STATE)
        self.assertEqual(last_sent.cur_frame, OutputFrameIndex.HP_VOLUME)
        self.assertEqual(last_sent.data, 955)

        # 超过 1200ms 保护窗口后，物理旋钮变化 920 正常同步
        clock.advance(1.3)
        transport.inject_frame(Cmd.OUTPUT_STATE, 920, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.HP_VOLUME)
        self.assertEqual(ctrl.state.hp_volume, 920)

    def test_linked_volume_sends_single_analog_frame(self) -> None:
        ctrl, transport, clock = self._make_connected_controller()
        # 开启 HP+OPT 并联动
        ctrl.set_output_mask(int(OutputBit.HP | OutputBit.OPT))
        ctrl.set_volume_linked(True)
        transport.sent_reports.clear()

        clock.advance(0.2)
        # 当前 hp=940, opt=990 -> max=990，步进 -1 (-0.5dB) -> hp=935, opt=985
        self.assertTrue(ctrl.step_main_volume(-1))
        self.assertEqual(ctrl.state.hp_volume, 935)
        self.assertEqual(ctrl.state.opt_volume, 985)
        sent = transport.decoded_sent()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].cur_frame, OutputFrameIndex.HP_VOLUME)
        self.assertEqual(sent[0].data, 935)

    def test_vu_wanted_subscribe_and_unsubscribe(self) -> None:
        ctrl, transport, clock = self._make_connected_controller()
        vu_events: List[VuSnapshot] = []
        ctrl.add_vu_listener(vu_events.append)

        # 打开窗口 -> 立即订阅
        ctrl.set_vu_wanted(True)
        cmds = [(f.cmd, f.data, f.crc_valid) for f in transport.decoded_sent()]
        self.assertIn((Cmd.VU_SUBSCRIPTION, 1, True), cmds)

        # 注入实时 VU 帧
        transport.inject_raw(_build_vu_report(seq=1, peak_l=32768, peak_r=16384, peak_m=8192))
        self.assertTrue(ctrl.state.vu.subscribed)
        self.assertGreater(ctrl.state.vu.left.height, 0.8)
        self.assertTrue(len(vu_events) >= 1)

        # 隐藏到托盘 -> 立即退订并清零电平条
        transport.sent_reports.clear()
        ctrl.set_vu_wanted(False)
        cmds2 = [(f.cmd, f.data, f.crc_valid) for f in transport.decoded_sent()]
        self.assertIn((Cmd.VU_SUBSCRIPTION, 0, True), cmds2)
        self.assertFalse(ctrl.state.vu.subscribed)
        self.assertEqual(ctrl.state.vu.left.height, 0.0)

    def test_controls_eq_scene_cycle_and_legacy_fallback(self) -> None:
        ctrl, transport, clock = self._make_connected_controller()

        # EQ 切换：OFF 写 0x110E=-1，EQ2 写 0x1206=1
        ctrl.set_eq_index(0)
        sent_cmds = [(f.cmd, f.data) for f in transport.decoded_sent()]
        self.assertIn((Cmd.SWITCH_MCU_CONFIG, 0xFFFFFFFF), sent_cmds)
        transport.sent_reports.clear()

        ctrl.set_eq_index(2)
        sent_cmds = [(f.cmd, f.data) for f in transport.decoded_sent()]
        self.assertIn((Cmd.EQ_CURRENT_CONFIG, 1), sent_cmds)
        transport.sent_reports.clear()

        # 循环范围至少保留 1 项保护
        toasts: List[tuple[str, str]] = []
        ctrl.add_toast_listener(lambda msg, lvl: toasts.append((msg, lvl)))
        ctrl.set_cycle_mask("scene", 1)
        self.assertFalse(ctrl.toggle_cycle_bit("scene", 1))
        self.assertTrue(any(lvl == "warning" for _, lvl in toasts))

        # 场景保存与调用
        transport.sent_reports.clear()
        self.assertTrue(ctrl.save_scene(1))
        self.assertEqual(ctrl.state.current_scene, 1)
        self.assertIn((Cmd.SCENE_SAVE, 2), [(f.cmd, f.data) for f in transport.decoded_sent()])

        # Legacy 回退测试
        transport.inject_frame(Cmd.WEB_FEATURE_FLAG, WEB_FEATURE_LEGACY)
        self.assertEqual(ctrl.state.protocol_mode, "legacy")
        transport.sent_reports.clear()
        ctrl.set_analog_balance(-5)
        self.assertIn((Cmd.LEGACY_CHANNEL_BALANCE, 5), [(f.cmd, f.data) for f in transport.decoded_sent()])


if __name__ == "__main__":
    unittest.main()
