"""DX1 II Helper 应用主入口：单实例防多开、托盘托管、主窗与 Extra 扩展窗协调。"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Optional

from PySide6.QtCore import QObject, QRect, Qt, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from . import APP_ID, APP_NAME, SINGLE_INSTANCE_KEY, __version__
from .autostart import is_autostart_enabled, set_autostart
from .main_window import MainWindow
from .theme import AppSettings, get_app_font, load_settings, save_settings
from .tray import TrayManager, render_tray_icon


def _try_wake_existing_instance(key: str = SINGLE_INSTANCE_KEY) -> bool:
    """尝试向已运行实例发送唤醒指令，若成功返回 True。"""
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
    """基于 QLocalServer 的单实例守护器，收到重复启动请求时唤醒已有主面板。"""

    def __init__(self, key: str, on_wake, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._key = key
        self._on_wake = on_wake
        self._server = QLocalServer(self)
        # 清理上次异常崩溃遗留的孤立管道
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


def _create_controller() -> Any:
    """安全加载 Dx1iiController（若协议模块尚未就绪则返回 None 供预览）。"""
    try:
        from .controller import Dx1iiController

        return Dx1iiController()
    except Exception:
        return None


def _create_extra_window(controller: Any, accent_key: str) -> Any:
    """安全加载 ExtraWindow（由 ui-extra 模块提供）。"""
    try:
        from .extra_window import ExtraWindow

        return ExtraWindow(controller=controller, accent_key=accent_key)
    except TypeError:
        try:
            from .extra_window import ExtraWindow

            return ExtraWindow(controller, accent_key)
        except Exception:
            return None
    except Exception:
        return None


class Dx1iiHelperApp(QObject):
    """顶层应用协调器：连接 Controller、MainWindow、ExtraWindow、TrayManager 与配置。"""

    def __init__(self, qt_app: QApplication, *, start_minimized: bool = False) -> None:
        super().__init__()
        self._qt_app = qt_app
        self._settings: AppSettings = load_settings()
        self._autostart = is_autostart_enabled()
        self._closing = False

        # 控制器
        self._controller = _create_controller()

        # 主悬浮窗
        self._main_window = MainWindow(
            controller=self._controller,
            accent_key=self._settings.accent,
            pinned=self._settings.pinned,
            vu_collapsed=self._settings.vu_collapsed,
            vu_muted=self._settings.vu_muted,
            autostart_enabled=self._autostart,
        )

        # Extra 侧边扩展窗
        self._extra_window = _create_extra_window(self._controller, self._settings.accent)
        if self._extra_window is not None:
            self._wire_extra_window()

        # 托盘管理器
        self._tray = TrayManager(
            accent_key=self._settings.accent,
            autostart_enabled=self._autostart,
        )

        self._wire_signals()

        # 将状态更新同步到托盘和 Extra 窗口
        self._main_window._sig_state.connect(self._on_state_updated)
        if self._controller is not None:
            self._on_state_updated(self._controller.state)

        # 单实例监听
        self._guard = SingleInstanceGuard(SINGLE_INSTANCE_KEY, self._wake_from_second_instance, self)

        # 应用图标
        self._qt_app.setWindowIcon(
            render_tray_icon(self._settings.accent, connected=True, standby=False, muted=False)
        )
        self._tray.show()

        # 启动控制器后台连接
        if self._controller is not None:
            start_fn = getattr(self._controller, "start", None)
            if callable(start_fn):
                start_fn()

        if not start_minimized:
            QTimer.singleShot(40, lambda: self._main_window.show_panel(self._tray.geometry()))

    def _wire_extra_window(self) -> None:
        extra = self._extra_window
        vis_sig = getattr(extra, "visibility_changed", None)
        if vis_sig is not None:
            vis_sig.connect(self._main_window.set_extra_state)

        self._main_window.set_extra_active_checker(
            lambda: bool(extra.isVisible() and extra.isActiveWindow())
        )
        self._main_window.geometry_changed.connect(self._on_main_geometry_changed)

    def _wire_signals(self) -> None:
        mw = self._main_window
        tr = self._tray

        # 主窗偏好变更持久化
        mw.accent_changed.connect(self._on_accent_changed)
        mw.pinned_changed.connect(self._on_pinned_changed)
        mw.vu_pref_changed.connect(self._on_vu_pref_changed)
        mw.autostart_toggled.connect(self._on_autostart_toggled)
        mw.extra_toggle_requested.connect(self._toggle_extra_window)
        mw.panel_visibility_changed.connect(self._on_panel_visibility_changed)

        # 托盘快捷动作
        tr.toggle_panel_requested.connect(self._toggle_main_panel)
        tr.toggle_extra_requested.connect(self._open_extra_from_tray)
        tr.output_bit_toggled.connect(self._on_tray_output_bit)
        tr.fixed_0db_toggled.connect(mw.confirm_and_set_fixed_0db)
        tr.input_selected.connect(lambda v: mw._call_ctrl("set_input", v))
        tr.gain_selected.connect(lambda v: mw._call_ctrl("set_high_gain", v))
        tr.eq_selected.connect(lambda i: mw._call_ctrl("set_eq_index", i))
        tr.scene_called.connect(lambda s: mw._call_ctrl("call_scene", s))
        tr.mute_toggled.connect(lambda: mw._call_ctrl("toggle_mute"))
        tr.standby_toggled.connect(lambda s: mw._call_ctrl("set_standby", s))
        tr.autostart_toggled.connect(self._on_autostart_toggled)
        tr.reconnect_requested.connect(lambda: mw._call_ctrl("reconnect"))
        tr.quit_requested.connect(self.shutdown)

    def _on_state_updated(self, state: Any) -> None:
        self._tray.update_state(state)
        if self._extra_window is not None:
            updater = getattr(self._extra_window, "update_state", None)
            if callable(updater):
                updater(state)

    def _on_accent_changed(self, accent_key: str) -> None:
        self._settings.accent = accent_key
        save_settings(self._settings)
        self._tray.apply_accent(accent_key)
        self._qt_app.setWindowIcon(
            render_tray_icon(accent_key, connected=True, standby=False, muted=False)
        )
        if self._extra_window is not None:
            applier = getattr(self._extra_window, "apply_accent", None)
            if callable(applier):
                applier(accent_key)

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
                self._main_window.show_toast("修改开机自启注册表失败", level="error")

    def _on_panel_visibility_changed(self, visible: bool) -> None:
        self._tray.set_panel_visible(visible)
        if not visible and self._extra_window is not None and self._extra_window.isVisible():
            self._extra_window.hide()
            self._main_window.set_extra_state(False)

    def _toggle_main_panel(self) -> None:
        self._main_window.toggle_panel(self._tray.geometry())

    def _wake_from_second_instance(self) -> None:
        self._main_window.show_panel(self._tray.geometry())

    def _toggle_extra_window(self) -> None:
        if self._extra_window is None:
            self._main_window.show_toast("高级设置模块尚未就绪", level="warning")
            self._main_window.set_extra_state(False)
            return
        anchor = self._main_window.frameGeometry()
        toggler = getattr(self._extra_window, "toggle_attached", None)
        if callable(toggler):
            toggler(anchor)
        else:
            if self._extra_window.isVisible():
                self._extra_window.hide()
            else:
                self._extra_window.show()
        self._main_window.set_extra_state(self._extra_window.isVisible())

    def _open_extra_from_tray(self) -> None:
        if not self._main_window.isVisible():
            self._main_window.show_panel(self._tray.geometry())
        if self._extra_window is not None and not self._extra_window.isVisible():
            self._toggle_extra_window()

    def _on_main_geometry_changed(self, rect: QRect) -> None:
        if self._extra_window is not None and self._extra_window.isVisible():
            reposition = getattr(self._extra_window, "reposition_to_anchor", None)
            if callable(reposition):
                reposition(rect)

    def _on_tray_output_bit(self, bit: int) -> None:
        state = self._controller.state if self._controller is not None else self._main_window._state
        cur_mask = int(getattr(state, "output_mask", 0)) if state is not None else 0
        if (cur_mask & bit) and ((cur_mask ^ bit) == 0):
            # 拦截取消最后一路输出，立即恢复托盘菜单勾选态
            if state is not None:
                self._tray.update_state(state)
            if self._main_window.isVisible():
                self._main_window.show_toast("至少需要保留 1 路输出", level="warning")
            return
        self._main_window._on_output_bit_clicked(bit)

    def shutdown(self) -> None:
        """幂等释放控制线程、HID 句柄、单实例监听并退出。"""
        if self._closing:
            return
        self._closing = True

        self._main_window.prepare_for_quit()
        if self._extra_window is not None:
            self._extra_window.hide()
        self._main_window.hide_panel()
        self._tray.hide()
        self._guard.close()

        if self._controller is not None:
            for fn_name in ("close", "stop"):
                fn = getattr(self._controller, fn_name, None)
                if callable(fn):
                    try:
                        fn()
                    except Exception:
                        pass
                    break

        self._qt_app.quit()


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="Topping DX1 II G-Helper 风格托盘控制程序")
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="启动后仅驻留系统托盘，不自动弹出主控制面板",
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

    # 单实例防多开：已有实例运行时直接唤醒并退出当前进程
    if _try_wake_existing_instance(SINGLE_INSTANCE_KEY):
        return 0

    host = Dx1iiHelperApp(qt_app, start_minimized=args.minimized)
    qt_app.aboutToQuit.connect(host.shutdown)
    return qt_app.exec()
