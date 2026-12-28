"""Topping-Helper v2.0.0 应用主入口：单实例防多开、托盘/菜单栏托管、主窗与 Extra 扩展窗协调。"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Optional

from PySide6.QtCore import QObject, QRect, Qt, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from . import APP_ID, APP_NAME, SINGLE_INSTANCE_KEY, __version__
from .autostart import is_autostart_enabled, set_autostart
from .constants import SUPPORTED_FAMILIES
from .controller import ToppingController
from .extra_window import ExtraWindow
from .main_window import MainWindow
from .theme import AppSettings, get_app_font, load_settings, save_settings
from .tray import TrayManager, render_tray_icon


def _try_wake_existing_instance(key: str = SINGLE_INSTANCE_KEY) -> bool:
    sock = QLocalSocket()
    sock.connectToServer(key)
    if sock.waitForConnected(250):
        sock.write(b"SHOW\n")
        sock.flush()
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


class SingleInstanceGuard(QObject):
    """基于 QLocalServer 的单实例守护器，重复启动时自动唤醒已有实例主面板。"""

    def __init__(self, key: str, on_wake, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._key = key
        self._on_wake = on_wake
        self._server = QLocalServer(self)
        QLocalServer.removeServer(key)
        self._server.listen(key)
        self._server.newConnection.connect(self._handle_connection)

    def _handle_connection(self) -> None:
        while self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            if conn is None:
                continue
            triggered = [False]

            def _trigger_once(c: QLocalSocket = conn, flag=triggered) -> None:
                if flag[0]:
                    return
                data = bytes(c.readAll()).decode("utf-8", errors="ignore").strip()
                if not data or "SHOW" in data.upper():
                    flag[0] = True
                    self._on_wake()
                c.disconnectFromServer()

            conn.readyRead.connect(_trigger_once)
            conn.disconnected.connect(_trigger_once)
            conn.disconnected.connect(conn.deleteLater)
            if conn.bytesAvailable() > 0 or conn.state() == QLocalSocket.LocalSocketState.UnconnectedState:
                _trigger_once()

    def close(self) -> None:
        self._server.close()
        QLocalServer.removeServer(self._key)


class ToppingHelperApp(QObject):
    """顶层应用协调器：连接 ToppingController、MainWindow、ExtraWindow、TrayManager 与持久化配置。"""

    def __init__(
        self,
        qt_app: QApplication,
        *,
        start_minimized: bool = False,
        demo_family: Optional[str] = None,
        enable_single_instance: bool = True,
    ) -> None:
        super().__init__()
        self._qt_app = qt_app
        self._settings: AppSettings = load_settings()
        self._autostart = is_autostart_enabled()
        self._closing = False

        self._controller = ToppingController()
        self._main_window = MainWindow(
            controller=self._controller,
            accent_key=self._settings.accent,
            pinned=self._settings.pinned,
            vu_collapsed=self._settings.vu_collapsed,
            vu_muted=self._settings.vu_muted,
            autostart_enabled=self._autostart,
        )
        self._extra_window = ExtraWindow(controller=self._controller, accent_key=self._settings.accent)
        self._tray = TrayManager(accent_key=self._settings.accent, autostart_enabled=self._autostart)

        self._wire_signals()

        self._main_window._sig_state.connect(self._on_state_updated)
        self._on_state_updated(self._controller.state)

        self._guard = (
            SingleInstanceGuard(SINGLE_INSTANCE_KEY, self._wake_from_second_instance, self)
            if enable_single_instance
            else None
        )

        self._qt_app.setWindowIcon(render_tray_icon(self._settings.accent, connected=True, standby=False, muted=False))
        self._tray.show()

        if demo_family:
            self._controller.start_demo(demo_family)
        else:
            self._controller.start()

        if not start_minimized:
            QTimer.singleShot(50, lambda: self._main_window.show_panel(self._tray.geometry()))

    def _wire_signals(self) -> None:
        mw = self._main_window
        ex = self._extra_window
        tr = self._tray

        ex.visibility_changed.connect(mw.set_extra_state)
        ex.demo_requested.connect(self._on_demo_requested)
        mw.set_extra_active_checker(lambda: bool(ex.isVisible() and ex.isActiveWindow()))
        mw.geometry_changed.connect(self._on_main_geometry_changed)

        mw.accent_changed.connect(self._on_accent_changed)
        mw.pinned_changed.connect(self._on_pinned_changed)
        mw.vu_pref_changed.connect(self._on_vu_pref_changed)
        mw.autostart_toggled.connect(self._on_autostart_toggled)
        mw.extra_toggle_requested.connect(self._toggle_extra_window)
        mw.panel_visibility_changed.connect(self._on_panel_visibility_changed)
        mw.demo_requested.connect(self._on_demo_requested)

        tr.toggle_panel_requested.connect(self._toggle_main_panel)
        tr.toggle_extra_requested.connect(self._open_extra_from_tray)
        tr.output_bit_toggled.connect(self._on_tray_output_bit)
        tr.output_mode_selected.connect(lambda m: mw._call_ctrl("set_output_mode", m))
        tr.fixed_0db_toggled.connect(mw.confirm_and_set_fixed_0db)
        tr.input_selected.connect(lambda v: mw._call_ctrl("set_input", v))
        tr.gain_selected.connect(lambda v: mw._call_ctrl("set_high_gain", v))
        tr.output_level_selected.connect(lambda v: mw._call_ctrl("set_output_level", v))
        tr.eq_selected.connect(lambda i: mw._call_ctrl("set_eq_index", i))
        tr.scene_called.connect(lambda s: mw._call_ctrl("call_scene", s))
        tr.mute_toggled.connect(lambda: mw._call_ctrl("toggle_mute"))
        tr.standby_toggled.connect(lambda s: mw._call_ctrl("set_standby", s))
        tr.autostart_toggled.connect(self._on_autostart_toggled)
        tr.reconnect_requested.connect(lambda: mw._call_ctrl("reconnect"))
        tr.demo_requested.connect(self._on_demo_requested)
        tr.quit_requested.connect(self.shutdown)

    def _on_state_updated(self, state: Any) -> None:
        self._tray.update_state(state)
        self._extra_window.update_state(state)

    def _on_demo_requested(self, family: str) -> None:
        if family:
            self._controller.start_demo(family)
        else:
            self._controller.stop_demo(restart_real=True)

    def _on_accent_changed(self, accent_key: str) -> None:
        self._settings.accent = accent_key
        save_settings(self._settings)
        self._tray.apply_accent(accent_key)
        self._qt_app.setWindowIcon(render_tray_icon(accent_key, connected=True, standby=False, muted=False))
        self._extra_window.apply_accent(accent_key)

    def _on_pinned_changed(self, pinned: bool) -> None:
        self._settings.pinned = pinned
        save_settings(self._settings)

    def _on_vu_pref_changed(self, collapsed: bool, muted: bool) -> None:
        self._settings.vu_collapsed = collapsed
        self._settings.vu_muted = muted
        save_settings(self._settings)

    def _on_autostart_toggled(self, enabled: bool) -> None:
        ok = set_autostart(enabled)
        actual = is_autostart_enabled() if ok else self._autostart
        self._autostart = actual
        self._main_window.set_autostart_checked(actual)
        self._tray.set_autostart_checked(actual)
        if self._main_window.isVisible():
            if ok:
                self._main_window.show_toast(
                    "已开启开机静默自启动" if actual else "已关闭开机自启动",
                    level="success",
                    duration_ms=1700,
                )
            else:
                self._main_window.show_toast("修改开机自启动配置失败", level="error")

    def _on_panel_visibility_changed(self, visible: bool) -> None:
        self._tray.set_panel_visible(visible)
        if not visible and self._extra_window.isVisible():
            self._extra_window.hide()
            self._main_window.set_extra_state(False)

    def _toggle_main_panel(self) -> None:
        self._main_window.toggle_panel(self._tray.geometry())

    def _wake_from_second_instance(self) -> None:
        self._main_window.show_panel(self._tray.geometry())

    def _toggle_extra_window(self) -> None:
        anchor = self._main_window.frameGeometry()
        self._extra_window.toggle_attached(anchor)
        self._main_window.set_extra_state(self._extra_window.isVisible())

    def _open_extra_from_tray(self) -> None:
        if not self._main_window.isVisible():
            self._main_window.show_panel(self._tray.geometry())
        if not self._extra_window.isVisible():
            self._toggle_extra_window()

    def _on_main_geometry_changed(self, rect: QRect) -> None:
        if self._extra_window.isVisible():
            self._extra_window.reposition_to_anchor(rect)

    def _on_tray_output_bit(self, bit: int) -> None:
        state = self._controller.state
        cur_mask = int(getattr(state, "output_mask", 0))
        if (cur_mask & bit) and ((cur_mask ^ bit) == 0):
            self._tray.update_state(state)
            if self._main_window.isVisible():
                self._main_window.show_toast("至少需要保留 1 路输出", level="warning")
            return
        self._main_window._on_output_bit_clicked(bit)

    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True

        self._main_window.prepare_for_quit()
        self._extra_window.hide()
        self._main_window.hide_panel()
        self._tray.hide()
        if self._guard is not None:
            self._guard.close()
        try:
            self._controller.close()
        except Exception:
            pass
        self._qt_app.quit()


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description=f"{APP_NAME} v{__version__} - 拓品多机型轻量化桌面托盘控制程序 (macOS / Windows)",
    )
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="启动后仅静默驻留菜单栏/系统托盘，不自动弹出主控制面板",
    )
    parser.add_argument(
        "--demo",
        choices=SUPPORTED_FAMILIES,
        default=None,
        help="以虚拟设备协议模拟模式启动（可选：dx1ii / dx5ii / e50ii / dx9d / d900）",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{APP_NAME} {__version__}",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    qt_app = QApplication(sys.argv if argv is None else [sys.argv[0], *argv])
    qt_app.setApplicationName(APP_NAME)
    qt_app.setApplicationVersion(__version__)
    qt_app.setOrganizationName(APP_ID)
    qt_app.setQuitOnLastWindowClosed(False)
    qt_app.setFont(get_app_font(9))

    if not args.demo and _try_wake_existing_instance(SINGLE_INSTANCE_KEY):
        return 0

    host = ToppingHelperApp(
        qt_app,
        start_minimized=args.minimized,
        demo_family=args.demo,
        enable_single_instance=(args.demo is None),
    )
    qt_app.aboutToQuit.connect(host.shutdown)
    return qt_app.exec()
