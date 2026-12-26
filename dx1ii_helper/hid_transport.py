"""Windows 原生 ctypes HID 传输层（零第三方依赖）。

直接调用 setupapi.dll / hid.dll / kernel32.dll，使用 FILE_SHARE_READ | FILE_SHARE_WRITE
与 FILE_FLAG_OVERLAPPED 实现非阻塞收发、拔插自动重连与干净的句柄/线程回收。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import queue
import re
import struct
import threading
import unicodedata
from typing import Callable, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Windows API 常量与结构体
# ---------------------------------------------------------------------------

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

TARGET_VID = 0x152A
TARGET_PID = 0x8750
TARGET_USAGE_PAGE = 0xFF00
TARGET_USAGE = 0x0001
TARGET_REPORT_LEN = 17

_ZERO_17 = b"\x00" * 17
_ZERO_16 = b"\x00" * 16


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


# 绑定 Windows DLL（使用 use_last_error=True 避免线程间 GetLastError 竞态）
_hid = ctypes.WinDLL("hid", use_last_error=True)
_setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_setupapi.SetupDiGetClassDevsW.argtypes = [
    ctypes.POINTER(GUID),
    wintypes.LPCWSTR,
    wintypes.HWND,
    wintypes.DWORD,
]
_setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p

_setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.POINTER(GUID),
    wintypes.DWORD,
    ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
]
_setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL

_setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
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

_kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
_kernel32.CreateFileW.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateEventW.restype = wintypes.HANDLE
_kernel32.SetEvent.argtypes = [wintypes.HANDLE]
_kernel32.SetEvent.restype = wintypes.BOOL
_kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
_kernel32.ResetEvent.restype = wintypes.BOOL
_kernel32.ReadFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(OVERLAPPED),
]
_kernel32.ReadFile.restype = wintypes.BOOL
_kernel32.WriteFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(OVERLAPPED),
]
_kernel32.WriteFile.restype = wintypes.BOOL
_kernel32.GetOverlappedResult.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(OVERLAPPED),
    ctypes.POINTER(wintypes.DWORD),
    wintypes.BOOL,
]
_kernel32.GetOverlappedResult.restype = wintypes.BOOL
_kernel32.WaitForMultipleObjects.argtypes = [
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
    wintypes.BOOL,
    wintypes.DWORD,
]
_kernel32.WaitForMultipleObjects.restype = wintypes.DWORD
_kernel32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED)]
_kernel32.CancelIoEx.restype = wintypes.BOOL


# ---------------------------------------------------------------------------
# 设备信息与枚举
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class HidDeviceInfo:
    """已枚举的 Topping HID 接口元数据。"""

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


def _normalize_product_name(name: str) -> str:
    norm = unicodedata.normalize("NFKC", name or "").upper().replace("Ⅱ", "II")
    return re.sub(r"[^A-Z0-9]", "", norm)


def _sanitize_serial(serial: str) -> Optional[str]:
    text = (serial or "").strip()
    if not text:
        return None
    alnum = re.sub(r"[^A-Za-z0-9]", "", text)
    if alnum and all(ch == "0" for ch in alnum):
        return None
    return text


def _is_dx1_compatible_name(product_name: str) -> bool:
    norm = _normalize_product_name(product_name)
    if not norm:
        return True
    if "DX1" in norm:
        return True
    return False


def enumerate_dx1ii_devices() -> List[HidDeviceInfo]:
    """枚举本机所有匹配的 Topping DX1 II 控制 HID 接口。"""
    guid = GUID()
    _hid.HidD_GetHidGuid(ctypes.byref(guid))
    hdev = _setupapi.SetupDiGetClassDevsW(
        ctypes.byref(guid),
        None,
        None,
        DIGCF_PRESENT | DIGCF_DEVICEINTERFACE,
    )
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
            if not _setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, ctypes.byref(did), buf, req.value, None, None
            ):
                continue

            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            lower_path = path.lower()
            if f"vid_{TARGET_VID:04x}" not in lower_path or f"pid_{TARGET_PID:04x}" not in lower_path:
                continue

            h = _kernel32.CreateFileW(
                path,
                0,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                0,
                None,
            )
            if h == INVALID_HANDLE_VALUE:
                continue
            try:
                attr = HIDD_ATTRIBUTES()
                attr.Size = ctypes.sizeof(attr)
                if not _hid.HidD_GetAttributes(h, ctypes.byref(attr)):
                    continue
                if attr.VendorID != TARGET_VID or attr.ProductID != TARGET_PID:
                    continue

                caps = HIDP_CAPS()
                ppd = ctypes.c_void_p()
                if not _hid.HidD_GetPreparsedData(h, ctypes.byref(ppd)):
                    continue
                try:
                    _hid.HidP_GetCaps(ppd, ctypes.byref(caps))
                finally:
                    _hid.HidD_FreePreparsedData(ppd)

                if (
                    caps.InputReportByteLength != TARGET_REPORT_LEN
                    or caps.OutputReportByteLength != TARGET_REPORT_LEN
                ):
                    continue

                if not (
                    (caps.UsagePage == TARGET_USAGE_PAGE and caps.Usage == TARGET_USAGE)
                    or caps.UsagePage == 0x0001
                ):
                    continue

                pbuf = ctypes.create_unicode_buffer(256)
                sbuf = ctypes.create_unicode_buffer(256)
                pname = pbuf.value.strip() if _hid.HidD_GetProductString(h, pbuf, ctypes.sizeof(pbuf)) else ""
                sname = _sanitize_serial(
                    sbuf.value if _hid.HidD_GetSerialNumberString(h, sbuf, ctypes.sizeof(sbuf)) else ""
                )
                if not _is_dx1_compatible_name(pname):
                    continue

                matches.append(
                    HidDeviceInfo(
                        path=path,
                        vid=attr.VendorID,
                        pid=attr.ProductID,
                        revision=attr.VersionNumber,
                        product_name=pname or "DX1 II",
                        serial_number=sname,
                        usage_page=caps.UsagePage,
                        usage=caps.Usage,
                        input_report_length=caps.InputReportByteLength,
                        output_report_length=caps.OutputReportByteLength,
                    )
                )
            finally:
                _kernel32.CloseHandle(h)
    finally:
        _setupapi.SetupDiDestroyDeviceInfoList(hdev)

    # 优先精确匹配 UsagePage=0xFF00, Usage=0x0001 且产品名含 DX1 的接口
    matches.sort(
        key=lambda d: (
            0 if (d.usage_page == TARGET_USAGE_PAGE and d.usage == TARGET_USAGE) else 1,
            0 if "DX1" in _normalize_product_name(d.product_name) else 1,
        )
    )
    return matches


def find_dx1ii_device() -> Optional[HidDeviceInfo]:
    """返回首个匹配的 Topping DX1 II 控制 HID 接口。"""
    devices = enumerate_dx1ii_devices()
    return devices[0] if devices else None


# ---------------------------------------------------------------------------
# 异步 Overlapped HID 传输实现
# ---------------------------------------------------------------------------

class WinHidTransport:
    """线程安全的 Windows 原生 HID 传输层，内置后台读/写线程与 1.5s 自动重连。"""

    def __init__(
        self,
        on_report: Optional[Callable[[bytes], None]] = None,
        on_connect: Optional[Callable[[HidDeviceInfo], None]] = None,
        on_disconnect: Optional[Callable[[str], None]] = None,
        reconnect_interval: float = 1.5,
        write_timeout_ms: int = 1000,
    ) -> None:
        self._on_report = on_report
        self._on_connect = on_connect
        self._on_disconnect = on_disconnect
        self._reconnect_interval = max(0.3, float(reconnect_interval))
        self._write_timeout_ms = max(200, int(write_timeout_ms))

        self._lock = threading.Lock()
        self._handle: Optional[int] = None
        self._handle_refs: int = 0
        self._handle_closing: bool = False
        self._generation: int = 0
        self._device_info: Optional[HidDeviceInfo] = None

        self._stop_event = threading.Event()
        self._reconnect_event = threading.Event()
        self._write_queue: queue.Queue[Optional[Tuple[int, bytes]]] = queue.Queue(maxsize=512)

        # Windows 内核事件用于即时打断挂起的 Overlapped Read/Write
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

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._handle is not None and not self._handle_closing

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
            self._io_cancel_event = _kernel32.CreateEventW(None, True, False, None)

        self._writer_thread = threading.Thread(
            target=self._writer_loop, name="dx1ii-hid-writer", daemon=True
        )
        self._reader_thread = threading.Thread(
            target=self._reader_supervisor_loop, name="dx1ii-hid-reader", daemon=True
        )
        self._writer_thread.start()
        self._reader_thread.start()

    def reconnect(self) -> None:
        """强制断开当前句柄并立即触发重新扫描连接。"""
        self._trigger_disconnect("manual_reconnect")
        self._reconnect_event.set()

    def send(self, report: bytes) -> bool:
        """将 16 字节帧或 17 字节 HID 报文放入线程安全写队列。"""
        if len(report) == TARGET_REPORT_LEN - 1:
            packet = b"\x00" + report
        elif len(report) == TARGET_REPORT_LEN:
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
        """干净取消挂起 IO、停止读写线程并释放所有 Windows 内核句柄。"""
        # 若仍在线且有少量收尾报文（如 VU 退订），短暂等待写队列排空
        if flush_timeout > 0 and self.is_connected and not self._write_queue.empty():
            import time as _time
            deadline = _time.monotonic() + flush_timeout
            while not self._write_queue.empty() and _time.monotonic() < deadline and self.is_connected:
                _time.sleep(0.01)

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

        # 确保残留句柄已释放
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

    # ------------------------------------------------------------------
    # 句柄引用计数管理（保证读/写并发安全，绝不提前 CloseHandle）
    # ------------------------------------------------------------------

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

    # ------------------------------------------------------------------
    # 连接、读取与写入循环
    # ------------------------------------------------------------------

    def _open_device(self) -> Optional[HidDeviceInfo]:
        info = find_dx1ii_device()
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

        # 增大 Windows HID 输入环形缓冲区，防止 connectState=1 突发 270+ 帧丢包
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
        buf = ctypes.create_string_buffer(TARGET_REPORT_LEN)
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

                # 断开后稍候再扫描，若收到手动 reconnect 信号则立即唤醒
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

                ok = _kernel32.ReadFile(
                    h, buf, TARGET_REPORT_LEN, ctypes.byref(bytes_read), ctypes.byref(ov)
                )
                if not ok:
                    err = ctypes.get_last_error()
                    if err == ERROR_IO_PENDING:
                        if wait_handles is not None:
                            wait_res = _kernel32.WaitForMultipleObjects(2, wait_handles, False, 500)
                        else:
                            wait_res = WAIT_TIMEOUT

                        if wait_res == WAIT_OBJECT_0:
                            if not _kernel32.GetOverlappedResult(
                                h, ctypes.byref(ov), ctypes.byref(bytes_read), False
                            ):
                                ov_err = ctypes.get_last_error()
                                disconnect_reason = f"read_failed:{ov_err}"
                                break
                        elif wait_res == WAIT_OBJECT_0 + 1:
                            # 取消事件触发：取消并等待内核释放 OVERLAPPED
                            _kernel32.CancelIoEx(h, ctypes.byref(ov))
                            _kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(bytes_read), True)
                            disconnect_reason = "cancelled"
                            break
                        elif wait_res == WAIT_TIMEOUT:
                            # 超时但仍在连接：继续等待同一个 pending ReadFile 直到取消或收包
                            # 为防止死等，循环 WaitForMultipleObjects 而不重发 ReadFile
                            completed = False
                            while not self._stop_event.is_set():
                                if wait_handles is None:
                                    break
                                w2 = _kernel32.WaitForMultipleObjects(2, wait_handles, False, 500)
                                if w2 == WAIT_OBJECT_0:
                                    if _kernel32.GetOverlappedResult(
                                        h, ctypes.byref(ov), ctypes.byref(bytes_read), False
                                    ):
                                        completed = True
                                    else:
                                        disconnect_reason = f"read_failed:{ctypes.get_last_error()}"
                                    break
                                if w2 == WAIT_OBJECT_0 + 1:
                                    _kernel32.CancelIoEx(h, ctypes.byref(ov))
                                    _kernel32.GetOverlappedResult(
                                        h, ctypes.byref(ov), ctypes.byref(bytes_read), True
                                    )
                                    disconnect_reason = "cancelled"
                                    break
                                if w2 == WAIT_FAILED:
                                    _kernel32.CancelIoEx(h, ctypes.byref(ov))
                                    _kernel32.GetOverlappedResult(
                                        h, ctypes.byref(ov), ctypes.byref(bytes_read), True
                                    )
                                    disconnect_reason = "wait_failed"
                                    break
                            if not completed:
                                if self._stop_event.is_set():
                                    _kernel32.CancelIoEx(h, ctypes.byref(ov))
                                    _kernel32.GetOverlappedResult(
                                        h, ctypes.byref(ov), ctypes.byref(bytes_read), True
                                    )
                                break
                        else:
                            _kernel32.CancelIoEx(h, ctypes.byref(ov))
                            _kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(bytes_read), True)
                            disconnect_reason = "wait_failed"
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
                # 快速跳过 DX1 II 高频空闲全零帧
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
                write_failed = False
                fail_reason = "write_failed"
                try:
                    _kernel32.ResetEvent(write_event)
                    ov = OVERLAPPED()
                    ov.hEvent = write_event
                    written = wintypes.DWORD(0)
                    raw_buf = ctypes.create_string_buffer(packet, len(packet))

                    ok = _kernel32.WriteFile(
                        h, raw_buf, len(packet), ctypes.byref(written), ctypes.byref(ov)
                    )
                    if not ok:
                        err = ctypes.get_last_error()
                        if err == ERROR_IO_PENDING:
                            if wait_handles is not None:
                                w = _kernel32.WaitForMultipleObjects(
                                    2, wait_handles, False, self._write_timeout_ms
                                )
                            else:
                                w = WAIT_TIMEOUT

                            if w == WAIT_OBJECT_0:
                                if not _kernel32.GetOverlappedResult(
                                    h, ctypes.byref(ov), ctypes.byref(written), False
                                ):
                                    write_failed = True
                                    fail_reason = f"write_ov_failed:{ctypes.get_last_error()}"
                            else:
                                _kernel32.CancelIoEx(h, ctypes.byref(ov))
                                _kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(written), True)
                                if w == WAIT_TIMEOUT:
                                    write_failed = True
                                    fail_reason = "write_timeout"
                        else:
                            write_failed = True
                            fail_reason = f"write_error:{err}"
                finally:
                    self._release_handle(h)
                    if write_failed:
                        self._trigger_disconnect(fail_reason, expected_gen=gen)
        finally:
            _kernel32.CloseHandle(write_event)
