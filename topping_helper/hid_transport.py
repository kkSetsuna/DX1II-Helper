"""Topping 跨平台原生 HID 传输层（macOS IOKit + Windows Win32 Overlapped，零第三方 C 库依赖）。

特性：
- macOS (`darwin`): 直接通过 CoreFoundation + IOKit.framework (`IOHIDManager` / `IOHIDDevice`)
  实现原生枚举、热插拔回调、非独占打开与 16 字节异步报表收发。
- Windows (`win32`): 直接通过 `setupapi.dll` / `hid.dll` / `kernel32.dll` Overlapped IO
  实现非阻塞读写、256 帧输入缓冲与自动热插拔重连（完整兼容多机型枚举）。
- 自动识别所有共享 16 字节 Shifted-Frame 协议的拓品桌面机型（VID=0x152A, PID=0x8750）：
  DX1 II / DX5 II (含 DX5 II 2000) / E50 II / DX9 Discrete / D900。
"""

from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass
import queue
import re
import struct
import sys
import threading
import time
import unicodedata
from typing import Callable, List, Optional, Tuple, Union


# ---------------------------------------------------------------------------
# Topping 设备标识与型号自动识别
# ---------------------------------------------------------------------------

TOPPING_VID = 0x152A
TOPPING_CONTROL_PIDS = frozenset({0x8750})
CONTROL_USAGE_PAGE_VENDOR = 0xFF00
CONTROL_USAGE_VENDOR = 0x0001
CONTROL_USAGE_PAGE_GENERIC = 0x0001
CONSUMER_USAGE_PAGE = 0x000C
REPORT_PAYLOAD_LEN = 16
WINDOWS_REPORT_LEN = 17

_ZERO_16 = b"\x00" * 16
_ZERO_17 = b"\x00" * 17


def normalize_product_name(name: str) -> str:
    """将 USB 产品名标准化为大写字母数字串（统一罗马数字 Ⅱ -> II）。"""
    norm = unicodedata.normalize("NFKC", name or "").upper().replace("Ⅱ", "II")
    return re.sub(r"[^A-Z0-9]", "", norm)


def sanitize_serial(serial: str) -> Optional[str]:
    """清理无效或全零序列号。"""
    text = (serial or "").strip()
    if not text:
        return None
    alnum = re.sub(r"[^A-Za-z0-9]", "", text)
    if alnum and all(ch == "0" for ch in alnum):
        return None
    return text


def detect_device_family(product_name: str, vid: int = TOPPING_VID, pid: int = 0x8750) -> str:
    """根据 USB VID/PID 与产品名称识别拓品设备家族。"""
    if vid != TOPPING_VID or pid not in TOPPING_CONTROL_PIDS:
        return "unknown"
    norm = normalize_product_name(product_name)
    stripped = re.sub(r"^TOPPING", "", norm)
    if not stripped:
        return "dx1ii"
    if "DX1II" in stripped or "DX12" in stripped or stripped == "DX1":
        return "dx1ii"
    if stripped in ("DX52000", "DX5II2000") or "DX5II" in stripped or "DX52" in stripped or "DX5" in stripped:
        return "dx5ii"
    if stripped == "E50II" or stripped.endswith("E50II") or "E50II" in stripped:
        return "e50ii"
    if "DX9D" in stripped or "DX9DISCRETE" in stripped:
        return "dx9d"
    if stripped == "D900" or stripped.endswith("D900"):
        return "d900"
    return "unknown"


def is_supported_topping_name(product_name: str) -> bool:
    return detect_device_family(product_name) != "unknown"


@dataclass(frozen=True)
class HidDeviceInfo:
    """已枚举的 Topping HID 控制接口元数据。"""

    path: str
    vid: int
    pid: int
    revision: int
    product_name: str
    serial_number: Optional[str]
    usage_page: int
    usage: int
    input_report_length: int
    output_report_length: int
    device_family: str = "dx1ii"
    location_id: int = 0

    @property
    def display_title(self) -> str:
        name = (self.product_name or "").strip()
        if name:
            return name if "TOPPING" in name.upper() else f"TOPPING {name}"
        fallback = {
            "dx1ii": "TOPPING DX1 II",
            "dx5ii": "TOPPING DX5 II",
            "e50ii": "TOPPING E50 II",
            "dx9d": "TOPPING DX9 Discrete",
            "d900": "TOPPING D900",
        }
        return fallback.get(self.device_family, "TOPPING Device")


def _device_sort_key(info: HidDeviceInfo) -> Tuple[int, int, int, str]:
    up_rank = 0 if (info.usage_page == CONTROL_USAGE_PAGE_VENDOR and info.usage == CONTROL_USAGE_VENDOR) else 1
    len_rank = 0 if info.input_report_length in (16, 17) else 1
    fam_order = {"dx1ii": 0, "dx5ii": 1, "e50ii": 2, "dx9d": 3, "d900": 4}
    return (up_rank, len_rank, fam_order.get(info.device_family, 9), info.path)


# ===========================================================================
# macOS 原生 IOKit / CoreFoundation 绑定与传输实现
# ===========================================================================

if sys.platform == "darwin":
    _cf_path = ctypes.util.find_library("CoreFoundation") or "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    _io_path = ctypes.util.find_library("IOKit") or "/System/Library/Frameworks/IOKit.framework/IOKit"
    _cf = ctypes.CDLL(_cf_path)
    _iokit = ctypes.CDLL(_io_path)

    CFTypeRef = ctypes.c_void_p
    CFAllocatorRef = ctypes.c_void_p
    CFStringRef = ctypes.c_void_p
    CFNumberRef = ctypes.c_void_p
    CFDictionaryRef = ctypes.c_void_p
    CFMutableDictionaryRef = ctypes.c_void_p
    CFSetRef = ctypes.c_void_p
    CFRunLoopRef = ctypes.c_void_p
    IOHIDManagerRef = ctypes.c_void_p
    IOHIDDeviceRef = ctypes.c_void_p
    CFIndex = ctypes.c_long
    IOReturn = ctypes.c_int32

    kCFAllocatorDefault = None
    kCFStringEncodingUTF8 = 0x08000100
    kCFNumberSInt32Type = 3
    kCFNumberSInt64Type = 4
    kIOReturnSuccess = 0
    kIOHIDOptionsTypeNone = 0
    kIOHIDReportTypeOutput = 1

    _cf.CFRelease.argtypes = [CFTypeRef]
    _cf.CFRelease.restype = None
    _cf.CFRetain.argtypes = [CFTypeRef]
    _cf.CFRetain.restype = CFTypeRef
    _cf.CFGetTypeID.argtypes = [CFTypeRef]
    _cf.CFGetTypeID.restype = ctypes.c_ulong
    _cf.CFStringGetTypeID.argtypes = []
    _cf.CFStringGetTypeID.restype = ctypes.c_ulong
    _cf.CFNumberGetTypeID.argtypes = []
    _cf.CFNumberGetTypeID.restype = ctypes.c_ulong

    _cf.CFStringCreateWithCString.argtypes = [CFAllocatorRef, ctypes.c_char_p, ctypes.c_uint32]
    _cf.CFStringCreateWithCString.restype = CFStringRef
    _cf.CFStringGetCString.argtypes = [CFStringRef, ctypes.c_char_p, CFIndex, ctypes.c_uint32]
    _cf.CFStringGetCString.restype = ctypes.c_bool

    _cf.CFNumberCreate.argtypes = [CFAllocatorRef, CFIndex, ctypes.c_void_p]
    _cf.CFNumberCreate.restype = CFNumberRef
    _cf.CFNumberGetValue.argtypes = [CFNumberRef, CFIndex, ctypes.c_void_p]
    _cf.CFNumberGetValue.restype = ctypes.c_bool

    _cf.CFDictionaryCreateMutable.argtypes = [CFAllocatorRef, CFIndex, ctypes.c_void_p, ctypes.c_void_p]
    _cf.CFDictionaryCreateMutable.restype = CFMutableDictionaryRef
    _cf.CFDictionarySetValue.argtypes = [CFMutableDictionaryRef, ctypes.c_void_p, ctypes.c_void_p]
    _cf.CFDictionarySetValue.restype = None

    _cf.CFSetGetCount.argtypes = [CFSetRef]
    _cf.CFSetGetCount.restype = CFIndex
    _cf.CFSetGetValues.argtypes = [CFSetRef, ctypes.POINTER(ctypes.c_void_p)]
    _cf.CFSetGetValues.restype = None

    _cf.CFRunLoopGetCurrent.argtypes = []
    _cf.CFRunLoopGetCurrent.restype = CFRunLoopRef
    _cf.CFRunLoopRunInMode.argtypes = [CFStringRef, ctypes.c_double, ctypes.c_bool]
    _cf.CFRunLoopRunInMode.restype = ctypes.c_int32
    _cf.CFRunLoopStop.argtypes = [CFRunLoopRef]
    _cf.CFRunLoopStop.restype = None

    _kCFRunLoopDefaultMode = CFStringRef.in_dll(_cf, "kCFRunLoopDefaultMode")
    _kCFTypeDictionaryKeyCallBacks = ctypes.addressof(ctypes.c_byte.in_dll(_cf, "kCFTypeDictionaryKeyCallBacks"))
    _kCFTypeDictionaryValueCallBacks = ctypes.addressof(ctypes.c_byte.in_dll(_cf, "kCFTypeDictionaryValueCallBacks"))

    IOHIDReportCallback = ctypes.CFUNCTYPE(
        None,
        ctypes.c_void_p,
        IOReturn,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint8),
        CFIndex,
    )
    IOHIDDeviceCallback = ctypes.CFUNCTYPE(
        None,
        ctypes.c_void_p,
        IOReturn,
        ctypes.c_void_p,
        IOHIDDeviceRef,
    )

    _iokit.IOHIDManagerCreate.argtypes = [CFAllocatorRef, ctypes.c_uint32]
    _iokit.IOHIDManagerCreate.restype = IOHIDManagerRef
    _iokit.IOHIDManagerSetDeviceMatching.argtypes = [IOHIDManagerRef, CFDictionaryRef]
    _iokit.IOHIDManagerSetDeviceMatching.restype = None
    _iokit.IOHIDManagerOpen.argtypes = [IOHIDManagerRef, ctypes.c_uint32]
    _iokit.IOHIDManagerOpen.restype = IOReturn
    _iokit.IOHIDManagerClose.argtypes = [IOHIDManagerRef, ctypes.c_uint32]
    _iokit.IOHIDManagerClose.restype = IOReturn
    _iokit.IOHIDManagerCopyDevices.argtypes = [IOHIDManagerRef]
    _iokit.IOHIDManagerCopyDevices.restype = CFSetRef
    _iokit.IOHIDManagerScheduleWithRunLoop.argtypes = [IOHIDManagerRef, CFRunLoopRef, CFStringRef]
    _iokit.IOHIDManagerScheduleWithRunLoop.restype = None
    _iokit.IOHIDManagerUnscheduleFromRunLoop.argtypes = [IOHIDManagerRef, CFRunLoopRef, CFStringRef]
    _iokit.IOHIDManagerUnscheduleFromRunLoop.restype = None
    _iokit.IOHIDManagerRegisterDeviceMatchingCallback.argtypes = [IOHIDManagerRef, IOHIDDeviceCallback, ctypes.c_void_p]
    _iokit.IOHIDManagerRegisterDeviceMatchingCallback.restype = None
    _iokit.IOHIDManagerRegisterDeviceRemovalCallback.argtypes = [IOHIDManagerRef, IOHIDDeviceCallback, ctypes.c_void_p]
    _iokit.IOHIDManagerRegisterDeviceRemovalCallback.restype = None

    _iokit.IOHIDDeviceOpen.argtypes = [IOHIDDeviceRef, ctypes.c_uint32]
    _iokit.IOHIDDeviceOpen.restype = IOReturn
    _iokit.IOHIDDeviceClose.argtypes = [IOHIDDeviceRef, ctypes.c_uint32]
    _iokit.IOHIDDeviceClose.restype = IOReturn
    _iokit.IOHIDDeviceGetProperty.argtypes = [IOHIDDeviceRef, CFStringRef]
    _iokit.IOHIDDeviceGetProperty.restype = CFTypeRef
    _iokit.IOHIDDeviceScheduleWithRunLoop.argtypes = [IOHIDDeviceRef, CFRunLoopRef, CFStringRef]
    _iokit.IOHIDDeviceScheduleWithRunLoop.restype = None
    _iokit.IOHIDDeviceUnscheduleFromRunLoop.argtypes = [IOHIDDeviceRef, CFRunLoopRef, CFStringRef]
    _iokit.IOHIDDeviceUnscheduleFromRunLoop.restype = None
    _iokit.IOHIDDeviceRegisterInputReportCallback.argtypes = [
        IOHIDDeviceRef,
        ctypes.POINTER(ctypes.c_uint8),
        CFIndex,
        IOHIDReportCallback,
        ctypes.c_void_p,
    ]
    _iokit.IOHIDDeviceRegisterInputReportCallback.restype = None
    _iokit.IOHIDDeviceSetReport.argtypes = [IOHIDDeviceRef, ctypes.c_uint32, CFIndex, ctypes.c_char_p, CFIndex]
    _iokit.IOHIDDeviceSetReport.restype = IOReturn

    def _cfstr(text: str) -> CFStringRef:
        return _cf.CFStringCreateWithCString(kCFAllocatorDefault, text.encode("utf-8"), kCFStringEncodingUTF8)

    def _cf_read_str(ref: CFTypeRef) -> str:
        if not ref or _cf.CFGetTypeID(ref) != _cf.CFStringGetTypeID():
            return ""
        buf = ctypes.create_string_buffer(512)
        if _cf.CFStringGetCString(ref, buf, len(buf), kCFStringEncodingUTF8):
            return buf.value.decode("utf-8", errors="replace").strip()
        return ""

    def _cf_read_int(ref: CFTypeRef, default: int = 0) -> int:
        if not ref or _cf.CFGetTypeID(ref) != _cf.CFNumberGetTypeID():
            return default
        val = ctypes.c_int64(0)
        if _cf.CFNumberGetValue(ref, kCFNumberSInt64Type, ctypes.byref(val)):
            return int(val.value)
        return default

    def _hid_get_int_prop(dev: IOHIDDeviceRef, key: str, default: int = 0) -> int:
        k = _cfstr(key)
        try:
            return _cf_read_int(_iokit.IOHIDDeviceGetProperty(dev, k), default)
        finally:
            if k:
                _cf.CFRelease(k)

    def _hid_get_str_prop(dev: IOHIDDeviceRef, key: str) -> str:
        k = _cfstr(key)
        try:
            return _cf_read_str(_iokit.IOHIDDeviceGetProperty(dev, k))
        finally:
            if k:
                _cf.CFRelease(k)

    def _make_vid_matching_dict(vid: int = TOPPING_VID) -> CFMutableDictionaryRef:
        d = _cf.CFDictionaryCreateMutable(
            kCFAllocatorDefault, 2, _kCFTypeDictionaryKeyCallBacks, _kCFTypeDictionaryValueCallBacks
        )
        k_vid = _cfstr("VendorID")
        c_vid = ctypes.c_int32(vid)
        v_vid = _cf.CFNumberCreate(kCFAllocatorDefault, kCFNumberSInt32Type, ctypes.byref(c_vid))
        try:
            _cf.CFDictionarySetValue(d, k_vid, v_vid)
        finally:
            if k_vid:
                _cf.CFRelease(k_vid)
            if v_vid:
                _cf.CFRelease(v_vid)
        return d

    def _inspect_iokit_device(dev: IOHIDDeviceRef) -> Optional[HidDeviceInfo]:
        vid = _hid_get_int_prop(dev, "VendorID", 0)
        pid = _hid_get_int_prop(dev, "ProductID", 0)
        if vid != TOPPING_VID or pid not in TOPPING_CONTROL_PIDS:
            return None
        usage_page = _hid_get_int_prop(dev, "PrimaryUsagePage", 0)
        usage = _hid_get_int_prop(dev, "PrimaryUsage", 0)
        if usage_page == CONSUMER_USAGE_PAGE:
            return None
        max_in = _hid_get_int_prop(dev, "MaxInputReportSize", 0)
        max_out = _hid_get_int_prop(dev, "MaxOutputReportSize", 0)
        if max_in < REPORT_PAYLOAD_LEN or max_out < REPORT_PAYLOAD_LEN or max_in > 64 or max_out > 64:
            return None
        if usage_page not in (CONTROL_USAGE_PAGE_VENDOR, CONTROL_USAGE_PAGE_GENERIC):
            return None

        product_name = _hid_get_str_prop(dev, "Product")
        serial = sanitize_serial(_hid_get_str_prop(dev, "SerialNumber"))
        revision = _hid_get_int_prop(dev, "VersionNumber", 0)
        location_id = _hid_get_int_prop(dev, "LocationID", 0)
        family = detect_device_family(product_name, vid, pid)
        if family == "unknown":
            return None

        path = f"iokit://{vid:04x}:{pid:04x}@{location_id:08x}/up{usage_page:04x}_u{usage:04x}"
        return HidDeviceInfo(
            path=path,
            vid=vid,
            pid=pid,
            revision=revision,
            product_name=product_name or family.upper(),
            serial_number=serial,
            usage_page=usage_page,
            usage=usage,
            input_report_length=max_in,
            output_report_length=max_out,
            device_family=family,
            location_id=location_id,
        )


class MacIOKitHidTransport:
    """线程安全的 macOS 原生 IOKit HID 传输层，支持热插拔与自动重连。"""

    def __init__(
        self,
        on_report: Optional[Callable[[bytes], None]] = None,
        on_connect: Optional[Callable[[HidDeviceInfo], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
        reconnect_interval: float = 1.5,
        preferred_path: Optional[str] = None,
    ) -> None:
        self._on_report = on_report
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._reconnect_interval = max(0.3, float(reconnect_interval))
        self._preferred_path = preferred_path

        self._lock = threading.Lock()
        self._started = False
        self._stop_event = threading.Event()
        self._reconnect_event = threading.Event()
        self._write_queue: queue.Queue[Optional[Tuple[int, bytes]]] = queue.Queue(maxsize=512)

        self._generation = 0
        self._active_dev: Optional[int] = None
        self._device_info: Optional[HidDeviceInfo] = None
        self._runloop_ref: Optional[int] = None

        self._io_thread: Optional[threading.Thread] = None
        self._writer_thread: Optional[threading.Thread] = None

        self._report_buf = None
        self._report_cb = None
        self._match_cb = None
        self._remove_cb = None

    def set_callbacks(
        self,
        on_report: Optional[Callable[[bytes], None]] = None,
        on_connect: Optional[Callable[[HidDeviceInfo], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._on_report = on_report
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect

    def set_preferred_path(self, path: Optional[str]) -> None:
        with self._lock:
            self._preferred_path = path

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._active_dev is not None

    @property
    def device_info(self) -> Optional[HidDeviceInfo]:
        with self._lock:
            return self._device_info

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop_event.clear()
            self._reconnect_event.set()

        self._writer_thread = threading.Thread(
            target=self._writer_loop, name="topping-hid-writer", daemon=True
        )
        self._io_thread = threading.Thread(
            target=self._runloop_thread_main, name="topping-hid-iokit", daemon=True
        )
        self._writer_thread.start()
        self._io_thread.start()

    def reconnect(self) -> None:
        self._reconnect_event.set()
        with self._lock:
            rl = self._runloop_ref
        if sys.platform == "darwin" and rl:
            _cf.CFRunLoopStop(rl)

    def send(self, report: bytes) -> bool:
        if len(report) == WINDOWS_REPORT_LEN:
            payload = report[1:]
        elif len(report) == REPORT_PAYLOAD_LEN:
            payload = report
        else:
            raise ValueError(f"Expected 16 or 17 bytes HID report, got {len(report)}")

        with self._lock:
            if self._active_dev is None or self._stop_event.is_set():
                return False
            gen = self._generation

        try:
            self._write_queue.put_nowait((gen, payload))
            return True
        except queue.Full:
            return False

    def close(self, flush_timeout: float = 0.15) -> None:
        if flush_timeout > 0 and self.is_connected and not self._write_queue.empty():
            deadline = time.monotonic() + flush_timeout
            while not self._write_queue.empty() and time.monotonic() < deadline and self.is_connected:
                time.sleep(0.01)

        with self._lock:
            if not self._started:
                return
            self._started = False
            self._stop_event.set()
            self._reconnect_event.set()
            rl = self._runloop_ref

        if sys.platform == "darwin" and rl:
            _cf.CFRunLoopStop(rl)

        self._drain_write_queue()
        try:
            self._write_queue.put_nowait(None)
        except queue.Full:
            pass

        io_t = self._io_thread
        wr_t = self._writer_thread
        if io_t and io_t.is_alive() and io_t is not threading.current_thread():
            io_t.join(timeout=2.5)
        if wr_t and wr_t.is_alive() and wr_t is not threading.current_thread():
            wr_t.join(timeout=2.5)

        self._io_thread = None
        self._writer_thread = None

    def _drain_write_queue(self) -> None:
        while True:
            try:
                item = self._write_queue.get_nowait()
                if item is None:
                    break
            except queue.Empty:
                break

    def _runloop_thread_main(self) -> None:
        if sys.platform != "darwin":
            return
        mgr = _iokit.IOHIDManagerCreate(kCFAllocatorDefault, kIOHIDOptionsTypeNone)
        if not mgr:
            return

        match_dict = _make_vid_matching_dict(TOPPING_VID)
        rl = _cf.CFRunLoopGetCurrent()
        with self._lock:
            self._runloop_ref = rl

        self._report_buf = (ctypes.c_uint8 * 64)()
        self._report_cb = IOHIDReportCallback(self._handle_input_report)
        self._match_cb = IOHIDDeviceCallback(self._handle_device_matched)
        self._remove_cb = IOHIDDeviceCallback(self._handle_device_removed)

        try:
            _iokit.IOHIDManagerSetDeviceMatching(mgr, match_dict)
            _iokit.IOHIDManagerRegisterDeviceMatchingCallback(mgr, self._match_cb, None)
            _iokit.IOHIDManagerRegisterDeviceRemovalCallback(mgr, self._remove_cb, None)
            _iokit.IOHIDManagerScheduleWithRunLoop(mgr, rl, _kCFRunLoopDefaultMode)
            if _iokit.IOHIDManagerOpen(mgr, kIOHIDOptionsTypeNone) != kIOReturnSuccess:
                return

            last_scan = 0.0
            while not self._stop_event.is_set():
                if self._reconnect_event.is_set():
                    self._reconnect_event.clear()
                    self._detach_active_device("manual_reconnect")
                    self._try_attach_from_manager(mgr, rl)
                    last_scan = time.monotonic()
                elif not self.is_connected and (time.monotonic() - last_scan) >= self._reconnect_interval:
                    self._try_attach_from_manager(mgr, rl)
                    last_scan = time.monotonic()
                _cf.CFRunLoopRunInMode(_kCFRunLoopDefaultMode, 0.25, False)
        finally:
            self._detach_active_device("closed")
            _iokit.IOHIDManagerUnscheduleFromRunLoop(mgr, rl, _kCFRunLoopDefaultMode)
            _iokit.IOHIDManagerClose(mgr, kIOHIDOptionsTypeNone)
            if match_dict:
                _cf.CFRelease(match_dict)
            _cf.CFRelease(mgr)
            with self._lock:
                self._runloop_ref = None

    def _try_attach_from_manager(self, mgr: int, rl: int) -> None:
        if self.is_connected or self._stop_event.is_set():
            return
        dev_set = _iokit.IOHIDManagerCopyDevices(mgr)
        if not dev_set:
            return
        candidates: List[Tuple[HidDeviceInfo, int]] = []
        try:
            count = _cf.CFSetGetCount(dev_set)
            if count > 0:
                arr = (ctypes.c_void_p * count)()
                _cf.CFSetGetValues(dev_set, arr)
                for i in range(count):
                    dev_ref = arr[i]
                    if not dev_ref:
                        continue
                    info = _inspect_iokit_device(dev_ref)
                    if info is not None:
                        candidates.append((info, int(dev_ref)))
            if not candidates:
                return

            with self._lock:
                preferred = self._preferred_path
            candidates.sort(key=lambda pair: (0 if (preferred and pair[0].path == preferred) else 1, _device_sort_key(pair[0])))
            for info, dev_ref in candidates:
                if self._attach_device(dev_ref, info, rl):
                    break
        finally:
            _cf.CFRelease(dev_set)

    def _attach_device(self, dev_ref: int, info: HidDeviceInfo, rl: int) -> bool:
        if _iokit.IOHIDDeviceOpen(dev_ref, kIOHIDOptionsTypeNone) != kIOReturnSuccess:
            return False
        _cf.CFRetain(dev_ref)
        buf_len = min(len(self._report_buf), max(REPORT_PAYLOAD_LEN, info.input_report_length))
        _iokit.IOHIDDeviceRegisterInputReportCallback(dev_ref, self._report_buf, buf_len, self._report_cb, None)
        _iokit.IOHIDDeviceScheduleWithRunLoop(dev_ref, rl, _kCFRunLoopDefaultMode)

        with self._lock:
            self._generation += 1
            self._active_dev = dev_ref
            self._device_info = info

        if self._on_connect and not self._stop_event.is_set():
            try:
                self._on_connect(info)
            except Exception:
                pass
        return True

    def _detach_active_device(self, reason: str) -> None:
        with self._lock:
            dev_ref = self._active_dev
            self._active_dev = None
            self._device_info = None
            rl = self._runloop_ref
        if dev_ref is None:
            return
        try:
            _iokit.IOHIDDeviceRegisterInputReportCallback(dev_ref, self._report_buf, 0, IOHIDReportCallback(0), None)
        except Exception:
            pass
        if rl:
            try:
                _iokit.IOHIDDeviceUnscheduleFromRunLoop(dev_ref, rl, _kCFRunLoopDefaultMode)
            except Exception:
                pass
        try:
            _iokit.IOHIDDeviceClose(dev_ref, kIOHIDOptionsTypeNone)
        except Exception:
            pass
        _cf.CFRelease(dev_ref)
        self._drain_write_queue()

        if self._on_disconnect and not self._stop_event.is_set() and reason != "closed":
            try:
                self._on_disconnect(reason)
            except Exception:
                pass

    def _handle_device_matched(self, _ctx, _res, _sender, dev_ref) -> None:
        if not dev_ref or self.is_connected or self._stop_event.is_set():
            return
        info = _inspect_iokit_device(dev_ref)
        if info is None:
            return
        with self._lock:
            preferred = self._preferred_path
            rl = self._runloop_ref
        if preferred and info.path != preferred:
            return
        if rl:
            self._attach_device(int(dev_ref), info, rl)

    def _handle_device_removed(self, _ctx, _res, _sender, dev_ref) -> None:
        if not dev_ref:
            return
        with self._lock:
            active = self._active_dev
        if active is not None and int(dev_ref) == int(active):
            self._detach_active_device("device_removed")

    def _handle_input_report(self, _ctx, result, _sender, _rtype, report_id, report_ptr, report_len) -> None:
        if result != kIOReturnSuccess or report_len <= 0 or not report_ptr:
            return
        raw = ctypes.string_at(report_ptr, int(report_len))
        if raw == _ZERO_16 or raw == _ZERO_17:
            return
        packet = (bytes([report_id & 0xFF]) + raw) if len(raw) == REPORT_PAYLOAD_LEN else raw
        cb = self._on_report
        if cb is not None and not self._stop_event.is_set():
            try:
                cb(packet)
            except Exception:
                pass

    def _writer_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._write_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if item is None:
                break

            expected_gen, payload = item
            with self._lock:
                if self._active_dev is None or self._generation != expected_gen:
                    continue
                dev_ref = self._active_dev
                _cf.CFRetain(dev_ref)

            try:
                ret = _iokit.IOHIDDeviceSetReport(dev_ref, kIOHIDReportTypeOutput, 0, payload, len(payload))
                if ret != kIOReturnSuccess:
                    self._reconnect_event.set()
                    with self._lock:
                        rl = self._runloop_ref
                    if rl:
                        _cf.CFRunLoopStop(rl)
                elif not self._write_queue.empty():
                    # 防止 macOS IOKit 突发连续写入压满设备 MCU 接收队列
                    self._stop_event.wait(0.012)
            finally:
                _cf.CFRelease(dev_ref)


# ===========================================================================
# Windows 原生 ctypes Overlapped HID 绑定与多机型传输实现
# ===========================================================================

if sys.platform == "win32":
    from ctypes import wintypes

    DIGCF_PRESENT = 0x00000002
    DIGCF_DEVICEINTERFACE = 0x00000010
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    OPEN_EXISTING = 3
    FILE_FLAG_OVERLAPPED = 0x40000000
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    WAIT_OBJECT_0 = 0x00000000
    WAIT_TIMEOUT = 0x00000102
    WAIT_FAILED = 0xFFFFFFFF
    ERROR_IO_PENDING = 997
    ERROR_OPERATION_ABORTED = 995
    ERROR_DEVICE_NOT_CONNECTED = 1167
    ERROR_GEN_FAILURE = 31

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("InterfaceClassGuid", GUID),
            ("Flags", wintypes.DWORD),
            ("Reserved", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class HIDD_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("Size", wintypes.ULONG),
            ("VendorID", wintypes.USHORT),
            ("ProductID", wintypes.USHORT),
            ("VersionNumber", wintypes.USHORT),
        ]

    class HIDP_CAPS(ctypes.Structure):
        _fields_ = [
            ("Usage", wintypes.USHORT),
            ("UsagePage", wintypes.USHORT),
            ("InputReportByteLength", wintypes.USHORT),
            ("OutputReportByteLength", wintypes.USHORT),
            ("FeatureReportByteLength", wintypes.USHORT),
            ("Reserved", wintypes.USHORT * 17),
            ("NumberLinkCollectionNodes", wintypes.USHORT),
            ("NumberInputButtonCaps", wintypes.USHORT),
            ("NumberInputValueCaps", wintypes.USHORT),
            ("NumberInputDataIndices", wintypes.USHORT),
            ("NumberOutputButtonCaps", wintypes.USHORT),
            ("NumberOutputValueCaps", wintypes.USHORT),
            ("NumberOutputDataIndices", wintypes.USHORT),
            ("NumberFeatureButtonCaps", wintypes.USHORT),
            ("NumberFeatureValueCaps", wintypes.USHORT),
            ("NumberFeatureDataIndices", wintypes.USHORT),
        ]

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_void_p),
            ("InternalHigh", ctypes.c_void_p),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    _hid = ctypes.WinDLL("hid", use_last_error=True)
    _setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
    _setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    _setupapi.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
    _setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL
    _setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    _setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL
    _setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    _setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

    _hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
    _hid.HidD_GetAttributes.argtypes = [wintypes.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
    _hid.HidD_GetAttributes.restype = wintypes.BOOL
    _hid.HidD_GetProductString.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
    _hid.HidD_GetProductString.restype = wintypes.BOOL
    _hid.HidD_GetSerialNumberString.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.ULONG]
    _hid.HidD_GetSerialNumberString.restype = wintypes.BOOL
    _hid.HidD_GetPreparsedData.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    _hid.HidD_GetPreparsedData.restype = wintypes.BOOL
    _hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    _hid.HidD_FreePreparsedData.restype = wintypes.BOOL
    _hid.HidD_SetNumInputBuffers.argtypes = [wintypes.HANDLE, wintypes.ULONG]
    _hid.HidD_SetNumInputBuffers.restype = wintypes.BOOL
    _hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
    _hid.HidP_GetCaps.restype = wintypes.LONG

    _kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    _kernel32.CreateFileW.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateEventW.restype = wintypes.HANDLE
    _kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    _kernel32.SetEvent.restype = wintypes.BOOL
    _kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
    _kernel32.ResetEvent.restype = wintypes.BOOL
    _kernel32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OVERLAPPED)]
    _kernel32.ReadFile.restype = wintypes.BOOL
    _kernel32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OVERLAPPED)]
    _kernel32.WriteFile.restype = wintypes.BOOL
    _kernel32.GetOverlappedResult.argtypes = [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED), ctypes.POINTER(wintypes.DWORD), wintypes.BOOL]
    _kernel32.GetOverlappedResult.restype = wintypes.BOOL
    _kernel32.WaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD]
    _kernel32.WaitForMultipleObjects.restype = wintypes.DWORD
    _kernel32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED)]
    _kernel32.CancelIoEx.restype = wintypes.BOOL


class WinHidTransport:
    """线程安全的 Windows 原生 Overlapped HID 多机型传输层（内置后台读写线程与 1.5s 自动重连）。"""

    def __init__(
        self,
        on_report: Optional[Callable[[bytes], None]] = None,
        on_connect: Optional[Callable[[HidDeviceInfo], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
        reconnect_interval: float = 1.5,
        write_timeout_ms: int = 1000,
        preferred_path: Optional[str] = None,
    ) -> None:
        self._on_report = on_report
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._reconnect_interval = max(0.3, float(reconnect_interval))
        self._write_timeout_ms = max(200, int(write_timeout_ms))
        self._preferred_path = preferred_path

        self._lock = threading.Lock()
        self._handle: Optional[int] = None
        self._handle_refs: int = 0
        self._handle_closing: bool = False
        self._generation: int = 0
        self._device_info: Optional[HidDeviceInfo] = None

        self._stop_event = threading.Event()
        self._reconnect_event = threading.Event()
        self._write_queue: queue.Queue[Optional[Tuple[int, bytes]]] = queue.Queue(maxsize=512)
        self._io_cancel_event: Optional[int] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._writer_thread: Optional[threading.Thread] = None
        self._started = False

    def set_callbacks(
        self,
        on_report: Optional[Callable[[bytes], None]] = None,
        on_connect: Optional[Callable[[HidDeviceInfo], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._on_report = on_report
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect

    def set_preferred_path(self, path: Optional[str]) -> None:
        with self._lock:
            self._preferred_path = path

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._handle is not None and not self._handle_closing

    @property
    def device_info(self) -> Optional[HidDeviceInfo]:
        with self._lock:
            return self._device_info

    def start(self) -> None:
        if sys.platform != "win32":
            return
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stop_event.clear()
            self._reconnect_event.set()
            self._io_cancel_event = _kernel32.CreateEventW(None, True, False, None)

        self._writer_thread = threading.Thread(target=self._writer_loop, name="topping-win-hid-writer", daemon=True)
        self._reader_thread = threading.Thread(target=self._reader_supervisor_loop, name="topping-win-hid-reader", daemon=True)
        self._writer_thread.start()
        self._reader_thread.start()

    def reconnect(self) -> None:
        self._trigger_disconnect("manual_reconnect")
        self._reconnect_event.set()

    def send(self, report: bytes) -> bool:
        if len(report) == REPORT_PAYLOAD_LEN:
            packet = b"\x00" + report
        elif len(report) == WINDOWS_REPORT_LEN:
            packet = report
        else:
            raise ValueError(f"Expected 16 or 17 bytes HID report, got {len(report)}")

        with self._lock:
            if self._handle is None or self._handle_closing or self._stop_event.is_set():
                return False
            gen = self._generation
        try:
            self._write_queue.put_nowait((gen, packet))
            return True
        except queue.Full:
            return False

    def close(self, flush_timeout: float = 0.15) -> None:
        if sys.platform != "win32":
            return
        if flush_timeout > 0 and self.is_connected and not self._write_queue.empty():
            deadline = time.monotonic() + flush_timeout
            while not self._write_queue.empty() and time.monotonic() < deadline and self.is_connected:
                time.sleep(0.01)

        with self._lock:
            if not self._started:
                return
            self._started = False
            self._stop_event.set()
            self._reconnect_event.set()
            cancel_ev = self._io_cancel_event
            h = self._handle
            if h is not None:
                self._handle_closing = True

        if cancel_ev:
            _kernel32.SetEvent(cancel_ev)
        if h is not None:
            _kernel32.CancelIoEx(h, None)

        self._drain_write_queue()
        try:
            self._write_queue.put_nowait(None)
        except queue.Full:
            pass

        reader = self._reader_thread
        writer = self._writer_thread
        if reader and reader.is_alive() and reader is not threading.current_thread():
            reader.join(timeout=2.5)
        if writer and writer.is_alive() and writer is not threading.current_thread():
            writer.join(timeout=2.5)
        self._reader_thread = None
        self._writer_thread = None

        with self._lock:
            rem_h = self._handle
            self._handle = None
            self._handle_refs = 0
            self._handle_closing = False
            self._device_info = None
            ev = self._io_cancel_event
            self._io_cancel_event = None
        if rem_h is not None:
            _kernel32.CloseHandle(rem_h)
        if ev:
            _kernel32.CloseHandle(ev)

    def _acquire_handle(self, expected_gen: Optional[int] = None) -> Tuple[Optional[int], int]:
        with self._lock:
            if self._handle is None or self._handle_closing:
                return None, self._generation
            if expected_gen is not None and self._generation != expected_gen:
                return None, self._generation
            self._handle_refs += 1
            return self._handle, self._generation

    def _release_handle(self, h: int) -> None:
        to_close: Optional[int] = None
        with self._lock:
            if self._handle == h:
                self._handle_refs = max(0, self._handle_refs - 1)
                if self._handle_closing and self._handle_refs == 0:
                    to_close = self._handle
                    self._handle = None
                    self._handle_closing = False
                    self._device_info = None
        if to_close is not None:
            _kernel32.CloseHandle(to_close)

    def _trigger_disconnect(self, reason: str, expected_gen: Optional[int] = None) -> bool:
        to_close: Optional[int] = None
        h_to_cancel: Optional[int] = None
        cancel_ev: Optional[int] = None
        did_disconnect = False
        with self._lock:
            if self._handle is None or self._handle_closing:
                return False
            if expected_gen is not None and self._generation != expected_gen:
                return False
            self._handle_closing = True
            h_to_cancel = self._handle
            cancel_ev = self._io_cancel_event
            did_disconnect = True
            if self._handle_refs == 0:
                to_close = self._handle
                self._handle = None
                self._handle_closing = False
                self._device_info = None
        if cancel_ev:
            _kernel32.SetEvent(cancel_ev)
        if h_to_cancel is not None:
            _kernel32.CancelIoEx(h_to_cancel, None)
        if to_close is not None:
            _kernel32.CloseHandle(to_close)
        self._drain_write_queue()
        if did_disconnect and self._on_disconnect and not self._stop_event.is_set():
            try:
                self._on_disconnect(reason)
            except Exception:
                pass
        return did_disconnect

    def _drain_write_queue(self) -> None:
        while True:
            try:
                item = self._write_queue.get_nowait()
                if item is None:
                    break
            except queue.Empty:
                break

    def _open_device(self) -> Optional[HidDeviceInfo]:
        info = find_topping_device(self._preferred_path)
        if info is None:
            return None
        h = _kernel32.CreateFileW(
            info.path,
            GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            FILE_FLAG_OVERLAPPED,
            None,
        )
        if h == INVALID_HANDLE_VALUE:
            return None
        _hid.HidD_SetNumInputBuffers(h, 256)
        with self._lock:
            if self._stop_event.is_set():
                _kernel32.CloseHandle(h)
                return None
            if self._io_cancel_event:
                _kernel32.ResetEvent(self._io_cancel_event)
            self._generation += 1
            self._handle = h
            self._handle_refs = 0
            self._handle_closing = False
            self._device_info = info
        return info

    def _reader_supervisor_loop(self) -> None:
        read_event = _kernel32.CreateEventW(None, True, False, None)
        if not read_event:
            return
        buf = ctypes.create_string_buffer(WINDOWS_REPORT_LEN)
        try:
            while not self._stop_event.is_set():
                info = self._open_device()
                if info is None:
                    self._reconnect_event.clear()
                    self._reconnect_event.wait(timeout=self._reconnect_interval)
                    continue
                if self._on_connect and not self._stop_event.is_set():
                    try:
                        self._on_connect(info)
                    except Exception:
                        pass
                self._read_session_loop(read_event, buf)
                if not self._stop_event.is_set():
                    self._reconnect_event.clear()
                    self._reconnect_event.wait(timeout=self._reconnect_interval)
        finally:
            _kernel32.CloseHandle(read_event)

    def _read_session_loop(self, read_event: int, buf: ctypes.Array[ctypes.c_char]) -> None:
        h, gen = self._acquire_handle()
        if h is None:
            return
        cancel_ev = self._io_cancel_event
        wait_handles = (wintypes.HANDLE * 2)(read_event, cancel_ev) if cancel_ev else None
        disconnect_reason = "disconnected"
        try:
            while not self._stop_event.is_set():
                _kernel32.ResetEvent(read_event)
                ov = OVERLAPPED()
                ov.hEvent = read_event
                bytes_read = wintypes.DWORD(0)
                ok = _kernel32.ReadFile(h, buf, WINDOWS_REPORT_LEN, ctypes.byref(bytes_read), ctypes.byref(ov))
                if not ok:
                    err = ctypes.get_last_error()
                    if err == ERROR_IO_PENDING:
                        completed = False
                        while not self._stop_event.is_set() and wait_handles is not None:
                            w = _kernel32.WaitForMultipleObjects(2, wait_handles, False, 500)
                            if w == WAIT_OBJECT_0:
                                if _kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(bytes_read), False):
                                    completed = True
                                else:
                                    disconnect_reason = f"read_failed:{ctypes.get_last_error()}"
                                break
                            if w == WAIT_OBJECT_0 + 1:
                                _kernel32.CancelIoEx(h, ctypes.byref(ov))
                                _kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(bytes_read), True)
                                disconnect_reason = "cancelled"
                                break
                            if w == WAIT_FAILED:
                                _kernel32.CancelIoEx(h, ctypes.byref(ov))
                                _kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(bytes_read), True)
                                disconnect_reason = "wait_failed"
                                break
                        if not completed:
                            if self._stop_event.is_set():
                                _kernel32.CancelIoEx(h, ctypes.byref(ov))
                                _kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(bytes_read), True)
                            break
                    elif err in (ERROR_DEVICE_NOT_CONNECTED, ERROR_GEN_FAILURE, ERROR_OPERATION_ABORTED):
                        disconnect_reason = f"device_removed:{err}"
                        break
                    else:
                        disconnect_reason = f"read_error:{err}"
                        break
                n = bytes_read.value
                if n <= 0:
                    continue
                raw = buf.raw[:n]
                if raw == _ZERO_17 or (n == 16 and raw == _ZERO_16):
                    continue
                cb = self._on_report
                if cb is not None:
                    try:
                        cb(raw)
                    except Exception:
                        pass
        finally:
            self._release_handle(h)
            self._trigger_disconnect(disconnect_reason, expected_gen=gen)

    def _writer_loop(self) -> None:
        write_event = _kernel32.CreateEventW(None, True, False, None)
        if not write_event:
            return
        try:
            while not self._stop_event.is_set():
                try:
                    item = self._write_queue.get(timeout=0.25)
                except queue.Empty:
                    continue
                if item is None:
                    break
                expected_gen, packet = item
                h, gen = self._acquire_handle(expected_gen=expected_gen)
                if h is None:
                    continue
                cancel_ev = self._io_cancel_event
                wait_handles = (wintypes.HANDLE * 2)(write_event, cancel_ev) if cancel_ev else None
                try:
                    _kernel32.ResetEvent(write_event)
                    ov = OVERLAPPED()
                    ov.hEvent = write_event
                    written = wintypes.DWORD(0)
                    ok = _kernel32.WriteFile(h, packet, len(packet), ctypes.byref(written), ctypes.byref(ov))
                    if not ok:
                        err = ctypes.get_last_error()
                        if err == ERROR_IO_PENDING and wait_handles is not None:
                            w = _kernel32.WaitForMultipleObjects(2, wait_handles, False, self._write_timeout_ms)
                            if w == WAIT_OBJECT_0:
                                if not _kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(written), False):
                                    self._trigger_disconnect(f"write_failed:{ctypes.get_last_error()}", expected_gen=gen)
                            else:
                                _kernel32.CancelIoEx(h, ctypes.byref(ov))
                                _kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(written), True)
                                if w == WAIT_OBJECT_0 + 1:
                                    self._trigger_disconnect("write_cancelled", expected_gen=gen)
                        elif err in (ERROR_DEVICE_NOT_CONNECTED, ERROR_GEN_FAILURE, ERROR_OPERATION_ABORTED):
                            self._trigger_disconnect(f"write_removed:{err}", expected_gen=gen)
                finally:
                    self._release_handle(h)
        finally:
            _kernel32.CloseHandle(write_event)


# ===========================================================================
# 跨平台统一枚举与工厂函数
# ===========================================================================

def _enumerate_windows_devices() -> List[HidDeviceInfo]:
    if sys.platform != "win32":
        return []
    guid = GUID()
    _hid.HidD_GetHidGuid(ctypes.byref(guid))
    hdev = _setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if not hdev or hdev == INVALID_HANDLE_VALUE:
        return []

    matches: List[HidDeviceInfo] = []
    cb_detail = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
    try:
        idx = 0
        while True:
            did = SP_DEVICE_INTERFACE_DATA()
            did.cbSize = ctypes.sizeof(did)
            if not _setupapi.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(guid), idx, ctypes.byref(did)):
                break
            idx += 1

            req = wintypes.DWORD(0)
            _setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(did), None, 0, ctypes.byref(req), None)
            if req.value <= 4:
                continue

            buf = ctypes.create_string_buffer(req.value)
            struct.pack_into("<I", buf, 0, cb_detail)
            if not _setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(did), buf, req.value, None, None):
                continue

            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            if f"vid_{TOPPING_VID:04x}" not in path.lower():
                continue

            h = _kernel32.CreateFileW(path, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, 0, None)
            if h == INVALID_HANDLE_VALUE:
                continue
            try:
                attr = HIDD_ATTRIBUTES()
                attr.Size = ctypes.sizeof(attr)
                if not _hid.HidD_GetAttributes(h, ctypes.byref(attr)):
                    continue
                if attr.VendorID != TOPPING_VID or attr.ProductID not in TOPPING_CONTROL_PIDS:
                    continue

                caps = HIDP_CAPS()
                ppd = ctypes.c_void_p()
                if not _hid.HidD_GetPreparsedData(h, ctypes.byref(ppd)):
                    continue
                try:
                    _hid.HidP_GetCaps(ppd, ctypes.byref(caps))
                finally:
                    _hid.HidD_FreePreparsedData(ppd)

                if caps.UsagePage == CONSUMER_USAGE_PAGE:
                    continue
                if caps.InputReportByteLength not in (16, 17) or caps.OutputReportByteLength not in (16, 17):
                    continue
                if caps.UsagePage not in (CONTROL_USAGE_PAGE_VENDOR, CONTROL_USAGE_PAGE_GENERIC):
                    continue

                pbuf = ctypes.create_unicode_buffer(256)
                sbuf = ctypes.create_unicode_buffer(256)
                pname = pbuf.value.strip() if _hid.HidD_GetProductString(h, pbuf, ctypes.sizeof(pbuf)) else ""
                sname = sanitize_serial(sbuf.value if _hid.HidD_GetSerialNumberString(h, sbuf, ctypes.sizeof(sbuf)) else "")
                family = detect_device_family(pname, attr.VendorID, attr.ProductID)
                if family == "unknown":
                    continue

                matches.append(
                    HidDeviceInfo(
                        path=path,
                        vid=attr.VendorID,
                        pid=attr.ProductID,
                        revision=attr.VersionNumber,
                        product_name=pname or family.upper(),
                        serial_number=sname,
                        usage_page=caps.UsagePage,
                        usage=caps.Usage,
                        input_report_length=caps.InputReportByteLength,
                        output_report_length=caps.OutputReportByteLength,
                        device_family=family,
                    )
                )
            finally:
                _kernel32.CloseHandle(h)
    finally:
        _setupapi.SetupDiDestroyDeviceInfoList(hdev)

    matches.sort(key=_device_sort_key)
    return matches


def enumerate_topping_devices() -> List[HidDeviceInfo]:
    """枚举本机当前连接的所有受支持拓品控制 HID 接口（支持 macOS / Windows）。"""
    if sys.platform == "darwin":
        mgr = _iokit.IOHIDManagerCreate(kCFAllocatorDefault, kIOHIDOptionsTypeNone)
        if not mgr:
            return []
        match_dict = _make_vid_matching_dict(TOPPING_VID)
        results: List[HidDeviceInfo] = []
        try:
            _iokit.IOHIDManagerSetDeviceMatching(mgr, match_dict)
            if _iokit.IOHIDManagerOpen(mgr, kIOHIDOptionsTypeNone) != kIOReturnSuccess:
                return []
            try:
                dev_set = _iokit.IOHIDManagerCopyDevices(mgr)
                if dev_set:
                    try:
                        count = _cf.CFSetGetCount(dev_set)
                        if count > 0:
                            arr = (ctypes.c_void_p * count)()
                            _cf.CFSetGetValues(dev_set, arr)
                            for i in range(count):
                                dev_ref = arr[i]
                                if not dev_ref:
                                    continue
                                info = _inspect_iokit_device(dev_ref)
                                if info is not None:
                                    results.append(info)
                    finally:
                        _cf.CFRelease(dev_set)
            finally:
                _iokit.IOHIDManagerClose(mgr, kIOHIDOptionsTypeNone)
        finally:
            if match_dict:
                _cf.CFRelease(match_dict)
            _cf.CFRelease(mgr)
        results.sort(key=_device_sort_key)
        return results

    if sys.platform == "win32":
        return _enumerate_windows_devices()

    return []


def find_topping_device(preferred_path: Optional[str] = None) -> Optional[HidDeviceInfo]:
    devices = enumerate_topping_devices()
    if not devices:
        return None
    if preferred_path:
        for d in devices:
            if d.path == preferred_path:
                return d
    return devices[0]


def create_default_hid_transport(
    on_report: Optional[Callable[[bytes], None]] = None,
    on_connect: Optional[Callable[[HidDeviceInfo], None]] = None,
    on_disconnect: Optional[Callable[[str], None]] = None,
    preferred_path: Optional[str] = None,
) -> Union[MacIOKitHidTransport, WinHidTransport]:
    """根据当前操作系统返回原生 HID 传输层（macOS -> IOKit，Windows -> Win32 Overlapped）。"""
    if sys.platform == "win32":
        return WinHidTransport(
            on_report=on_report,
            on_connect=on_connect,
            on_disconnect=on_disconnect,
            preferred_path=preferred_path,
        )
    return MacIOKitHidTransport(
        on_report=on_report,
        on_connect=on_connect,
        on_disconnect=on_disconnect,
        preferred_path=preferred_path,
    )
