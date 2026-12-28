"""Topping-Helper v2.0.0 多机型协议、传输识别、模拟器、控制器、自启动与跨平台界面单元测试。

注：所有测试均在纯内存中完成（Mock / Simulated Transport 与临时路径），绝不向真实硬件写入任何配置，
亦不改动宿主系统的真实自启动项或用户配置文件。
"""

from __future__ import annotations

import os
from pathlib import Path
import plistlib
import struct
import sys
import tempfile
import time
import unittest
from typing import Callable, List, Optional
from unittest import mock

from topping_helper import APP_NAME, BUNDLE_ID, __version__
from topping_helper import autostart
from topping_helper.constants import DEVICE_PROFILES, SUPPORTED_FAMILIES, get_device_profile
from topping_helper.controller import Dx1iiController, ToppingController
from topping_helper.device_state import DeviceState, VuSnapshot
from topping_helper.hid_transport import (
    HidDeviceInfo,
    TOPPING_VID,
    detect_device_family,
    is_supported_topping_name,
    normalize_product_name,
)
from topping_helper.protocol import (
    Cmd,
    CmdGen2,
    CycleRangeAssembler,
    Gen2SettingsAssembler,
    Gen2VuAssembler,
    HidFrame,
    MicStateAssembler,
    OutputBit,
    OutputFrameIndex,
    OutputStateAssembler,
    PeqUploadAssembler,
    ProtocolType,
    TOPPING_PID,
    VOLUME_RAW_MAX,
    VOLUME_RAW_MIN,
    WEB_FEATURE_LEGACY,
    WEB_FEATURE_NEXT,
    build_cycle_write_report,
    build_output_write_report,
    crc16_modbus,
    d900_volume_db_to_raw,
    d900_volume_raw_to_db,
    decode_auto_screen_off,
    decode_auto_standby,
    decode_balance,
    decode_bcd_version,
    decode_device_ui_state,
    decode_eq_enable_state,
    decode_frame,
    decode_gen2_balance_steps,
    decode_gen2_sampling,
    decode_knob_action,
    decode_peq_config_words,
    decode_sampling,
    decode_uac_versions,
    decode_vu_frame,
    dx5ii_volume_db_to_raw,
    dx5ii_volume_raw_to_db,
    e50ii_volume_db_to_raw,
    e50ii_volume_raw_to_db,
    encode_auto_screen_off,
    encode_auto_standby,
    encode_balance,
    encode_gen2_balance_steps,
    encode_gen2_report,
    encode_hid_report,
    encode_knob_action,
    encode_mute_word,
    encode_output_state_word,
    format_db_value,
    format_sample_rate,
    format_volume_db,
    gen2_volume_db_to_raw,
    gen2_volume_raw_to_db,
    is_valid_output_mask,
    is_vu_capabilities_supported,
    is_zero_frame,
    normalize_volume_raw,
    step_volume_raw,
    volume_db_to_raw,
    volume_raw_to_db,
    vu_peak_to_height,
)
from topping_helper.simulator import SimulatedHidTransport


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
            vid=TOPPING_VID,
            pid=TOPPING_PID,
            revision=0x0324,
            product_name="DX1 II",
            serial_number="TEST-SERIAL-001",
            usage_page=0xFF00,
            usage=0x0001,
            input_report_length=16,
            output_report_length=16,
            device_family="dx1ii",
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
    flags: int = 0x80 | 0x01 | (0x01 << 2) | (0x01 << 4),
    flags2: int = 0x00,
    peak_l: int = 32768,
    peak_r: int = 16384,
    peak_m: int = 8192,
    context: int = 1,
    fmt_byte: int = (6 << 4) | 2,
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


def _pack_name(name: str, words: int = 8) -> List[int]:
    raw = name.encode("utf-8")[: words * 4].ljust(words * 4, b"\x00")
    return list(struct.unpack(f"<{words}I", raw))


def _wait_until(predicate: Callable[[], bool], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.015)
    return predicate()


class TestMetadataAndDeviceDetection(unittest.TestCase):
    def test_version_and_profiles(self) -> None:
        self.assertEqual(APP_NAME, "Topping-Helper")
        self.assertEqual(__version__, "2.0.0")
        self.assertEqual(BUNDLE_ID, "com.topping.helper")
        self.assertEqual(SUPPORTED_FAMILIES, ("dx1ii", "dx5ii", "e50ii", "dx9d", "d900"))
        for fam in SUPPORTED_FAMILIES:
            prof = get_device_profile(fam)
            self.assertEqual(prof.family, fam)
            self.assertIn(fam, DEVICE_PROFILES)

    def test_detect_device_family_variants(self) -> None:
        cases = [
            ("DX1 II", "dx1ii"),
            ("TOPPING DX1 Ⅱ", "dx1ii"),
            ("DX5 II", "dx5ii"),
            ("TOPPING DX5Ⅱ", "dx5ii"),
            ("DX5 II 2000", "dx5ii"),
            ("DX5 2000", "dx5ii"),
            ("E50 II", "e50ii"),
            ("TOPPING E50 Ⅱ", "e50ii"),
            ("DX9 Discrete", "dx9d"),
            ("TOPPING DX9D", "dx9d"),
            ("D900", "d900"),
            ("TOPPING D900", "d900"),
            ("D10s", "unknown"),
            ("D50 III", "unknown"),
            ("L50 II", "unknown"),
        ]
        for name, expected in cases:
            self.assertEqual(detect_device_family(name), expected, msg=f"name={name}")
            self.assertEqual(is_supported_topping_name(name), expected != "unknown")

        self.assertEqual(detect_device_family("DX5 II", vid=0x0483, pid=0x5720), "unknown")
        self.assertEqual(detect_device_family("DX5 II", vid=TOPPING_VID, pid=0x9999), "unknown")
        self.assertEqual(normalize_product_name("TOPPING DX5 Ⅱ"), "TOPPINGDX5II")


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

    def test_shifted_frame_roundtrip_with_crc_and_gen2_cur_frame(self) -> None:
        rep = encode_hid_report(Cmd.MIC_STATE, 0x0001007F, ProtocolType.READ_NACK, 4, 1, include_crc=True)
        frame = decode_frame(rep)
        assert isinstance(frame, HidFrame)
        self.assertTrue(frame.crc_valid)

        bad = bytearray(rep)
        bad[10] ^= 0x01
        bad_frame = decode_frame(bytes(bad))
        assert isinstance(bad_frame, HidFrame)
        self.assertFalse(bad_frame.crc_valid)

        rep_dx5 = encode_gen2_report(CmdGen2.VOLUME, 40, ProtocolType.WRITE_NACK, family="dx5ii")
        f_dx5 = decode_frame(rep_dx5)
        assert isinstance(f_dx5, HidFrame)
        self.assertTrue(f_dx5.crc_valid)
        self.assertEqual(f_dx5.cur_frame, 0)

        rep_e50 = encode_gen2_report(CmdGen2.VOLUME, 40, ProtocolType.WRITE_NACK, family="e50ii")
        f_e50 = decode_frame(rep_e50)
        assert isinstance(f_e50, HidFrame)
        self.assertTrue(f_e50.crc_valid)
        self.assertEqual(f_e50.cur_frame, 1)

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

        corrupted = bytearray(rep[1:])
        corrupted[-1] ^= 0xFF
        self.assertIsNone(decode_vu_frame(bytes(corrupted)))


class TestVolumeAndFieldCodecs(unittest.TestCase):
    def test_dx1ii_volume_exact_mapping(self) -> None:
        self.assertEqual(normalize_volume_raw(-10), 0)
        self.assertEqual(normalize_volume_raw(890), 890)
        self.assertEqual(normalize_volume_raw(894), 890)
        self.assertEqual(normalize_volume_raw(895), 895)
        self.assertEqual(normalize_volume_raw(1200), 990)

        self.assertEqual(volume_raw_to_db(0), -99.0)
        self.assertEqual(volume_raw_to_db(670), -32.0)
        self.assertEqual(volume_raw_to_db(890), -10.0)
        self.assertEqual(volume_raw_to_db(895), -9.5)
        self.assertEqual(volume_raw_to_db(990), 0.0)

        self.assertEqual(volume_db_to_raw(-99.0), 0)
        self.assertEqual(volume_db_to_raw(-10.0), 890)
        self.assertEqual(volume_db_to_raw(-9.5), 895)
        self.assertEqual(volume_db_to_raw(0.0), 990)

        self.assertEqual(format_volume_db(890), "-10 dB")
        self.assertEqual(format_volume_db(895), "-9.5 dB")
        self.assertEqual(format_volume_db(990), "0 dB")
        self.assertEqual(format_db_value(6.5), "+6.5 dB")
        self.assertEqual(format_db_value(-0.01), "0.0 dB")

    def test_gen2_volume_codecs_all_models(self) -> None:
        # DX5 II / DX9D half_db
        self.assertEqual(dx5ii_volume_db_to_raw(0.0, "half_db"), 0)
        self.assertEqual(dx5ii_volume_db_to_raw(-24.5, "half_db"), 49)
        self.assertEqual(dx5ii_volume_db_to_raw(-99.0, "half_db"), 198)
        self.assertEqual(dx5ii_volume_raw_to_db(0, "half_db"), 0.0)
        self.assertEqual(dx5ii_volume_raw_to_db(49, "half_db"), -24.5)
        self.assertEqual(dx5ii_volume_raw_to_db(198, "half_db"), -99.0)

        # DX5 II / DX9D one_db
        self.assertEqual(dx5ii_volume_db_to_raw(-30.0, "one_db"), 30)
        self.assertEqual(dx5ii_volume_db_to_raw(-99.0, "one_db"), 99)
        self.assertEqual(dx5ii_volume_raw_to_db(30, "one_db"), -30.0)

        # E50 II piecewise (0..100: 0..-50dB by 0.5; 101..149: -51..-99dB by 1.0)
        self.assertEqual(e50ii_volume_db_to_raw(0.0), 0)
        self.assertEqual(e50ii_volume_db_to_raw(-25.5), 51)
        self.assertEqual(e50ii_volume_db_to_raw(-50.0), 100)
        self.assertEqual(e50ii_volume_db_to_raw(-51.0), 101)
        self.assertEqual(e50ii_volume_db_to_raw(-99.0), 149)
        self.assertEqual(e50ii_volume_raw_to_db(0), 0.0)
        self.assertEqual(e50ii_volume_raw_to_db(51), -25.5)
        self.assertEqual(e50ii_volume_raw_to_db(100), -50.0)
        self.assertEqual(e50ii_volume_raw_to_db(101), -51.0)
        self.assertEqual(e50ii_volume_raw_to_db(149), -99.0)

        # D900 (-99.0 .. +8.0 dB -> 0..214)
        self.assertEqual(d900_volume_db_to_raw(-99.0), 0)
        self.assertEqual(d900_volume_db_to_raw(0.0), 198)
        self.assertEqual(d900_volume_db_to_raw(8.0), 214)
        self.assertEqual(d900_volume_raw_to_db(0), -99.0)
        self.assertEqual(d900_volume_raw_to_db(198), 0.0)
        self.assertEqual(d900_volume_raw_to_db(214), 8.0)

        # Dispatch wrappers
        self.assertEqual(gen2_volume_raw_to_db("d900", gen2_volume_db_to_raw("d900", 5.5)), 5.5)
        self.assertEqual(gen2_volume_raw_to_db("e50ii", gen2_volume_db_to_raw("e50ii", -65.0)), -65.0)
        self.assertEqual(gen2_volume_raw_to_db("dx5ii", gen2_volume_db_to_raw("dx5ii", -18.5)), -18.5)

    def test_step_volume_across_10db_boundary(self) -> None:
        self.assertEqual(step_volume_raw(880, +1), 890)
        self.assertEqual(step_volume_raw(890, +1), 895)
        self.assertEqual(step_volume_raw(895, -1), 890)
        self.assertEqual(step_volume_raw(890, -1), 880)
        self.assertEqual(step_volume_raw(880, +3), 900)

    def test_balance_and_gen2_balance_codecs(self) -> None:
        for v in range(-19, 20):
            self.assertEqual(decode_balance(encode_balance(v)), v)
            self.assertEqual(decode_gen2_balance_steps(encode_gen2_balance_steps(v)), v)
        self.assertEqual(encode_gen2_balance_steps(-10), (-50) & 0xFFFFFFFF)
        self.assertEqual(decode_gen2_balance_steps((-50) & 0xFFFFFFFF), -10)
        self.assertEqual(decode_gen2_balance_steps(95), 19)
        self.assertIsNone(decode_balance(39))

    def test_versions_sampling_and_misc_codecs(self) -> None:
        self.assertEqual(decode_bcd_version(0x0600), "6.00")
        self.assertEqual(decode_bcd_version(0x0324), "3.24")
        self.assertIsNone(decode_bcd_version(0x03AF))
        self.assertEqual(decode_uac_versions(0x23241624), ("16.24", "23.24"))

        self.assertEqual(decode_sampling(192000), (192000, "PCM"))
        self.assertEqual(decode_sampling(2822400), (2822400, "DSD"))
        self.assertEqual(decode_gen2_sampling(6), (192000, "PCM"))
        self.assertEqual(decode_gen2_sampling(11), (2822400, "DSD"))
        self.assertEqual(decode_gen2_sampling(15), (45158400, "DSD"))
        self.assertEqual(decode_gen2_sampling(0), (None, None))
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
        self.assertTrue(decode_eq_enable_state(0x00C7))
        self.assertFalse(decode_eq_enable_state(0x00C5))
        self.assertTrue(is_vu_capabilities_supported(0x0214033F))
        self.assertFalse(is_valid_output_mask(int(OutputBit.HP), True))


class TestAssemblers(unittest.TestCase):
    def test_output_state_12_frame_assembly_and_incremental(self) -> None:
        asm = OutputStateAssembler()
        words = [
            0x00000F02,
            encode_output_state_word(int(OutputBit.HP | OutputBit.OPT), False, True, "analog", "both"),
            940, 890, 700, 990,
            encode_mute_word(False, True),
            0, 0, 0, 0, 0,
        ]
        result = None
        for idx, w in enumerate(words, start=1):
            snap, incr = asm.ingest(HidFrame(Cmd.OUTPUT_STATE, w, ProtocolType.WRITE_NACK, 12, idx))
            self.assertIsNone(incr)
            if idx == 12:
                result = snap

        assert result is not None
        self.assertEqual(result.output_mask, int(OutputBit.HP | OutputBit.OPT))
        self.assertTrue(result.volume_linked)
        self.assertEqual(result.peq_route, "both")
        self.assertTrue(result.opt_muted)

        snap2, incr2 = asm.ingest(
            HidFrame(Cmd.OUTPUT_STATE, 945, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.HP_VOLUME)
        )
        self.assertIsNone(snap2)
        self.assertEqual(incr2, {"hp_volume": 945})

    def test_cycle_range_and_mic_and_peq_assemblers(self) -> None:
        cyc_asm = CycleRangeAssembler()
        cyc_out = None
        for idx, w in enumerate([0x0001, 112, 7, 7, 255, 15, 7], start=1):
            cyc_out = cyc_asm.ingest(HidFrame(Cmd.CYCLE_RANGE, w, ProtocolType.WRITE_NACK, 7, idx))
        assert cyc_out is not None
        self.assertEqual(cyc_out.filter, 255)

        rep = build_cycle_write_report("fixedOutput", 5)
        f = decode_frame(rep)
        assert isinstance(f, HidFrame)
        self.assertEqual(f.cur_frame, 3)

        clock = FakeClock(10.0)
        mic_asm = MicStateAssembler(clock=clock)
        mic_out = None
        for idx, w in enumerate([0x0001007F, 0x00010E3F, 3, 63], start=1):
            mic_out = mic_asm.ingest(HidFrame(Cmd.MIC_STATE, w, ProtocolType.READ_NACK, 4, idx, crc_valid=True))
        assert mic_out is not None
        self.assertEqual(mic_out.volume, 63)

        peq_asm = PeqUploadAssembler()
        names = ["GPT HE400SE", "Sound Pro", "Dynamic"]
        peq_asm.ingest(HidFrame(Cmd.UPLOAD, 3, ProtocolType.WRITE_NACK, 2, 0))
        peq_asm.ingest(HidFrame(Cmd.UPLOAD, 0x5450445A, ProtocolType.WRITE_NACK, 2, 1))
        configs = None
        for name in names:
            raw_name = name.encode("utf-8").ljust(16, b"\x00")
            words = list(struct.unpack("<4I", raw_name)) + [1, 0x02000000, 1, 0x02000000] + [0] * 70
            for idx, w in enumerate(words):
                configs = peq_asm.ingest(HidFrame(Cmd.UPLOAD, w, ProtocolType.WRITE_NACK, 78, idx))
        assert configs is not None
        self.assertEqual([c.name for c in configs], names)

    def test_gen2_settings_assembler_all_4_gen2_models(self) -> None:
        asm = Gen2SettingsAssembler()

        # 1) DX5 II 45-frame legacy FW
        w45 = [0] * 45
        w45[0] = 1
        w45[1:9] = _pack_name("DX5 II")
        w45[9] = 49       # -24.5 dB
        w45[11] = 2       # coax
        w45[12] = 4       # hp_balanced
        w45[13] = 1       # high gain
        w45[17] = encode_gen2_balance_steps(-4)
        w45[18] = 3       # F-4
        w45[27] = 6       # 192kHz
        w45[42] = 0       # convolution
        w45[43] = 2       # c2
        w45[44] = 4       # s3
        snap = None
        for i, val in enumerate(w45):
            snap = asm.ingest(HidFrame(CmdGen2.GET_SETTINGS, val, ProtocolType.WRITE_NACK, 45, i, crc_valid=True), "dx5ii")
        assert snap is not None
        self.assertEqual(snap.device_name, "DX5 II")
        self.assertEqual(snap.volume_db, -24.5)
        self.assertEqual(snap.input_source, "coax")
        self.assertEqual(snap.output_mode_id, "hp_balanced")
        self.assertEqual(snap.balance_steps, -4)
        self.assertEqual(snap.crossfeed_type, "convolution")
        self.assertEqual(snap.crossfeed_conv, "c2")
        self.assertEqual(snap.crossfeed_simple, "s3")

        # 2) DX5 II 52-frame v2.40+ FW
        w52 = w45 + [0] * 7
        w52[48] = 30
        w52[51] = 5  # mute
        snap52 = None
        for i, val in enumerate(w52):
            snap52 = asm.ingest(HidFrame(CmdGen2.GET_SETTINGS, val, ProtocolType.WRITE_NACK, 52, i, crc_valid=True), "dx5ii")
        assert snap52 is not None
        self.assertEqual(snap52.auto_screen_off, 30)
        self.assertEqual(snap52.knob_double_action, "mute")

        # 3) E50 II 49-frame 1-based + interrupted mid-dump restart regression
        w49 = [0] * 49
        w49[0] = 1
        w49[1:9] = _pack_name("E50 II")
        w49[9] = e50ii_volume_db_to_raw(-62.0)
        w49[12] = 1  # trs
        w49[13] = 1  # peq on
        w49[14] = 2  # EQ3
        w49[29] = 1  # 5V
        w49[33] = encode_gen2_balance_steps(6)
        w49[35] = 60
        w49[36] = 1  # sampleRate
        # Simulate interrupted dump (frames 1..10) followed immediately by full fresh dump (frames 1..49)
        for i in range(10):
            self.assertIsNone(
                asm.ingest(HidFrame(CmdGen2.GET_SETTINGS, w49[i], ProtocolType.WRITE_NACK, 49, i + 1, crc_valid=True), "e50ii")
            )
        snap_e50 = None
        for i, val in enumerate(w49):
            snap_e50 = asm.ingest(HidFrame(CmdGen2.GET_SETTINGS, val, ProtocolType.WRITE_NACK, 49, i + 1, crc_valid=True), "e50ii")
        assert snap_e50 is not None
        self.assertEqual(snap_e50.volume_db, -62.0)
        self.assertEqual(snap_e50.output_mode_id, "trs")
        self.assertEqual(snap_e50.output_level, "5V")
        self.assertEqual(snap_e50.balance_steps, 6)
        self.assertEqual(snap_e50.display_mode, "sampleRate")

        # 4) DX9 Discrete 56-frame
        w56 = [0] * 56
        w56[0] = 1
        w56[1:9] = _pack_name("DX9 Discrete")
        w56[9] = 20  # -10.0 dB
        w56[11] = 6  # iis
        w56[12] = 10 # hp_xlr4
        w56[45] = 0x0210
        w56[46] = 0x0135
        w56[54] = 1
        w56[55] = 4
        snap_dx9 = None
        for i, val in enumerate(w56):
            snap_dx9 = asm.ingest(HidFrame(CmdGen2.GET_SETTINGS, val, ProtocolType.WRITE_NACK, 56, i, crc_valid=True), "dx9d")
        assert snap_dx9 is not None
        self.assertEqual(snap_dx9.input_source, "iis")
        self.assertEqual(snap_dx9.output_mode_id, "hp_xlr4")
        self.assertEqual(snap_dx9.software_version, "1.35")
        self.assertEqual(snap_dx9.peq_slot, 4)

        # 5) D900 51-frame (+6.0 dB)
        w51 = [0] * 51
        w51[0] = 1
        w51[1:9] = _pack_name("D900")
        w51[9] = d900_volume_db_to_raw(6.0)
        w51[11] = 5  # aes
        w51[12] = 1  # pre
        w51[13] = 1  # 5V
        w51[26] = 12 # DSD128
        w51[47] = 1
        w51[48] = 7
        w51[49] = 0x0120
        snap_d900 = None
        for i, val in enumerate(w51):
            snap_d900 = asm.ingest(HidFrame(CmdGen2.GET_SETTINGS, val, ProtocolType.WRITE_NACK, 51, i, crc_valid=True), "d900")
        assert snap_d900 is not None
        self.assertEqual(snap_d900.volume_db, 6.0)
        self.assertEqual(snap_d900.input_source, "aes")
        self.assertEqual(snap_d900.output_level, "5V")
        self.assertEqual(snap_d900.sample_format, "DSD")
        self.assertEqual(snap_d900.peq_slot, 7)

    def test_gen2_vu_assembler(self) -> None:
        vu_asm = Gen2VuAssembler()
        w0 = struct.unpack("<I", struct.pack("<hh", -12, -24))[0]
        w1 = struct.unpack("<I", struct.pack("<HH", 80, 60))[0]
        self.assertIsNone(vu_asm.ingest(HidFrame(CmdGen2.VU_DATA, w0, ProtocolType.WRITE_NACK, 2, 0)))
        res = vu_asm.ingest(HidFrame(CmdGen2.VU_DATA, w1, ProtocolType.WRITE_NACK, 2, 1))
        assert res is not None
        l_h, r_h, l_db, r_db = res
        self.assertEqual(l_db, -12.0)
        self.assertEqual(r_db, -24.0)
        self.assertAlmostEqual(l_h, 0.8, places=4)
        self.assertAlmostEqual(r_h, 0.6, places=4)


class TestControllerBehavior(unittest.TestCase):
    def _make_connected_dx1ii(self) -> tuple[ToppingController, MockHidTransport, FakeClock]:
        clock = FakeClock(1000.0)
        transport = MockHidTransport()
        ctrl = Dx1iiController(transport=transport, handshake_delay=0.0, clock=clock)
        transport.simulate_connect()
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

        for idx, w in enumerate([0x0F02, 0x0002, 940, 940, 20, 990, 0, 0, 0, 0, 0, 0], start=1):
            transport.inject_frame(Cmd.OUTPUT_STATE, w, ProtocolType.WRITE_NACK, 12, idx)
        for idx, w in enumerate([1, 112, 7, 7, 255, 15, 7], start=1):
            transport.inject_frame(Cmd.CYCLE_RANGE, w, ProtocolType.WRITE_NACK, 7, idx)
        for idx, w in enumerate([0x0001007F, 0x00010E3F, 3, 63], start=1):
            transport.inject_frame(Cmd.MIC_STATE, w, ProtocolType.READ_NACK, 4, idx, include_crc=True)

        transport.sent_reports.clear()
        return ctrl, transport, clock

    def test_dx1ii_handshake_throttle_echo_guard_and_legacy(self) -> None:
        ctrl, transport, clock = self._make_connected_dx1ii()
        st = ctrl.state
        self.assertTrue(st.connected)
        self.assertEqual(st.sync_status, "ready")
        self.assertEqual(st.software_version, "3.24")
        self.assertEqual(st.main_volume_text, "-5.0 dB")

        # 拖拽节流 + 1200ms 回显保护
        self.assertTrue(ctrl.set_main_volume_raw(945))
        clock.advance(0.02)
        ctrl.set_main_volume_raw(955)
        self.assertEqual(len(transport.sent_reports), 1)
        transport.inject_frame(Cmd.OUTPUT_STATE, 945, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.HP_VOLUME)
        self.assertEqual(ctrl.state.hp_volume, 955)
        clock.advance(0.06)
        ctrl._tick_once()
        self.assertEqual(transport.decoded_sent()[-1].data, 955)
        clock.advance(1.3)
        transport.inject_frame(Cmd.OUTPUT_STATE, 920, ProtocolType.WRITE_NACK, 12, OutputFrameIndex.HP_VOLUME)
        self.assertEqual(ctrl.state.hp_volume, 920)

        # VU 订阅与退订
        vu_events: List[VuSnapshot] = []
        ctrl.add_vu_listener(vu_events.append)
        ctrl.set_vu_wanted(True)
        self.assertIn((Cmd.VU_SUBSCRIPTION, 1, True), [(f.cmd, f.data, f.crc_valid) for f in transport.decoded_sent()])
        transport.inject_raw(_build_vu_report(seq=1, peak_l=32768, peak_r=16384, peak_m=8192))
        self.assertTrue(ctrl.state.vu.subscribed)
        ctrl.set_vu_wanted(False)
        self.assertFalse(ctrl.state.vu.subscribed)

        # Legacy 回退
        transport.inject_frame(Cmd.WEB_FEATURE_FLAG, WEB_FEATURE_LEGACY)
        self.assertEqual(ctrl.state.protocol_mode, "legacy")
        transport.sent_reports.clear()
        ctrl.set_analog_balance(-5)
        self.assertIn((Cmd.LEGACY_CHANNEL_BALANCE, 5), [(f.cmd, f.data) for f in transport.decoded_sent()])

    def test_simulator_roundtrip_all_5_families(self) -> None:
        for fam in SUPPORTED_FAMILIES:
            sim = SimulatedHidTransport(family=fam, emit_vu=False)
            ctrl = ToppingController(transport=sim, handshake_delay=0.0)
            ctrl.start()
            try:
                ok = _wait_until(lambda: ctrl.state.connected and ctrl.state.sync_status == "ready" and ctrl.state.peq_loaded)
                self.assertTrue(ok, msg=f"{fam} failed to sync: {ctrl.state}")
                prof = get_device_profile(fam)
                self.assertEqual(ctrl.state.device_family, fam)
                self.assertTrue(ctrl.state.is_simulated)
                self.assertGreaterEqual(len(ctrl.state.peq_names), 3)

                # 静音切换
                self.assertTrue(ctrl.toggle_mute())
                self.assertTrue(_wait_until(lambda: ctrl.state.main_muted))
                self.assertTrue(ctrl.toggle_mute())
                self.assertTrue(_wait_until(lambda: not ctrl.state.main_muted))

                # 音量写入
                if fam == "dx1ii":
                    self.assertTrue(ctrl.set_main_volume_raw(860))
                    self.assertEqual(ctrl.state.main_volume_raw, 860)
                elif fam == "d900":
                    self.assertTrue(ctrl.set_main_volume_db(4.5))
                    self.assertEqual(ctrl.state.volume_db, 4.5)
                else:
                    self.assertTrue(ctrl.set_main_volume_db(-18.5))
                    self.assertEqual(ctrl.state.volume_db, -18.5)

                # 输入与输出切换
                if len(prof.input_options) >= 2:
                    second_in = prof.input_options[1].value
                    self.assertTrue(ctrl.set_input(second_in))
                    self.assertEqual(ctrl.state.input_source, second_in)
                if prof.output_mode == "enum" and len(prof.output_options) >= 2:
                    second_out = prof.output_options[1].value
                    self.assertTrue(ctrl.set_output_mode(second_out))
                    self.assertEqual(ctrl.state.output_mode_id, second_out)

                # 增益 / 输出电平 / Crossfeed / PEQ
                if prof.gain_kind == "hp_gain":
                    self.assertTrue(ctrl.set_high_gain(not ctrl.state.high_gain))
                elif prof.gain_kind == "output_level":
                    self.assertTrue(ctrl.set_output_level("5V"))
                    self.assertEqual(ctrl.state.output_level, "5V")
                if prof.supports_crossfeed:
                    self.assertTrue(ctrl.set_crossfeed("simple", simple="s3"))
                    self.assertEqual(ctrl.state.crossfeed_type, "simple")
                    self.assertEqual(ctrl.state.crossfeed_simple, "s3")

                self.assertTrue(ctrl.set_eq_index(0))
                self.assertEqual(ctrl.state.eq_index, 0)
                self.assertTrue(ctrl.set_eq_index(2))
                self.assertEqual(ctrl.state.eq_index, 2)
            finally:
                ctrl.close()


class TestAutostartAndOffscreenUi(unittest.TestCase):
    def test_macos_launch_agent_plist_generation(self) -> None:
        if sys.platform != "darwin":
            self.skipTest("仅在 macOS 上测试 LaunchAgent plist 写入")
        with tempfile.TemporaryDirectory() as tmp:
            fake_plist = Path(tmp) / f"{BUNDLE_ID}.plist"
            with mock.patch.object(autostart, "get_launch_agent_path", return_value=fake_plist):
                self.assertFalse(autostart.is_autostart_enabled())
                self.assertTrue(autostart.set_autostart(True))
                self.assertTrue(fake_plist.exists())
                self.assertTrue(autostart.is_autostart_enabled())

                data = plistlib.loads(fake_plist.read_bytes())
                self.assertEqual(data["Label"], BUNDLE_ID)
                self.assertTrue(data["RunAtLoad"])
                self.assertIn("--minimized", data["ProgramArguments"])

                self.assertTrue(autostart.set_autostart(False))
                self.assertFalse(fake_plist.exists())
                self.assertFalse(autostart.is_autostart_enabled())

    def test_offscreen_qt_ui_all_5_device_profiles(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from topping_helper.extra_window import ExtraWindow
        from topping_helper.main_window import MainWindow
        from topping_helper.tray import TrayManager

        app = QApplication.instance() or QApplication([])
        mock_transport = MockHidTransport()
        ctrl = ToppingController(transport=mock_transport, handshake_delay=0.0)
        mw = MainWindow(controller=ctrl)
        ex = ExtraWindow(controller=ctrl)
        tray = TrayManager()

        try:
            for fam in SUPPORTED_FAMILIES:
                ctrl.start_demo(fam)
                self.assertTrue(
                    _wait_until(lambda: ctrl.state.connected and ctrl.state.device_family == fam and ctrl.state.sync_status == "ready"),
                    msg=f"UI 切换至 {fam} 模拟同步超时",
                )
                app.processEvents()
                mw.update_state(ctrl.state)
                ex.update_state(ctrl.state)
                tray.update_state(ctrl.state)
                app.processEvents()

                pm_main = mw.grab()
                pm_extra = ex.grab()
                self.assertFalse(pm_main.isNull(), msg=f"{fam} MainWindow 渲染为空")
                self.assertFalse(pm_extra.isNull(), msg=f"{fam} ExtraWindow 渲染为空")
                self.assertGreater(pm_main.width(), 200)
                self.assertGreater(pm_extra.width(), 200)

            # 切回离线态
            ctrl.stop_demo(restart_real=False)
            app.processEvents()
            mw.update_state(ctrl.state)
            ex.update_state(ctrl.state)
            tray.update_state(ctrl.state)
            app.processEvents()
        finally:
            mw.prepare_for_quit()
            mw.close()
            ex.close()
            tray.hide()
            ctrl.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
