"""系统托盘 / macOS 菜单栏矢量图标绘制与多机型高频快捷菜单管理。

跨平台交互细节：
- macOS：左键点击菜单栏图标弹出/隐藏悬浮控台，右键点击菜单栏图标弹出高频快捷菜单（避免 macOS setContextMenu 劫持左键）。
- Windows：左键点击任务栏托盘图标弹出/隐藏悬浮控台，右键点击弹出快捷菜单。
"""

from __future__ import annotations

import math
import sys
from typing import Any, Optional, Sequence

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import APP_NAME, __version__
from .constants import (
    DEVICE_MODEL_NAME,
    DEVICE_PROFILES,
    DEVICE_SHORT_NAME,
    GAIN_OPTIONS,
    OUTPUT_BIT_HP,
    OUTPUT_BIT_LO,
    OUTPUT_BIT_OPT,
    OUTPUT_LEVEL_OPTIONS,
    SCENE_SLOT_OPTIONS,
    SUPPORTED_FAMILIES,
    format_output_label,
    get_device_profile,
)
from .theme import (
    DEFAULT_ACCENT,
    apply_win11_rounded_corners,
    build_stylesheet,
    get_accent,
)


def render_tray_icon(
    accent_key: str = DEFAULT_ACCENT,
    *,
    connected: bool = True,
    standby: bool = False,
    muted: bool = False,
) -> QIcon:
    """绘制白底粉重点色高 DPI 矢量 DAC 旋钮图标（兼容 macOS 浅/深菜单栏与 Windows 任务栏）。"""
    acc = get_accent(accent_key)
    icon = QIcon()

    for size in (16, 20, 24, 32, 48, 64):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.scale(float(size) / 32.0, float(size) / 32.0)

        bg_rect = QRectF(1.4, 1.4, 29.2, 29.2)
        border_col = QColor("#E2C6D8" if (connected and not standby) else "#D9CEDC")
        p.setPen(QPen(border_col, 1.5))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(bg_rect, 7.6, 7.6)

        cx, cy = 16.0, 16.2
        if not connected:
            track_color, arc_color, knob_bg, knob_border, pointer_color = (
                QColor("#ECE6EE"), QColor("#C6BCCB"), QColor("#F7F4F8"), QColor("#D5CBD9"), QColor("#A69BAE")
            )
        elif standby:
            track_color, arc_color, knob_bg, knob_border, pointer_color = (
                QColor("#F3E8EF"), QColor("#DDA2BD"), QColor("#FDF7FA"), QColor("#E4C3D4"), QColor("#C986A5")
            )
        elif muted:
            track_color, arc_color, knob_bg, knob_border, pointer_color = (
                QColor("#FDE6EA"), QColor("#E11D48"), QColor("#FFF5F7"), QColor("#F9A8B8"), QColor("#E11D48")
            )
        else:
            track_color, arc_color, knob_bg, knob_border, pointer_color = (
                QColor("#F7DFEC"), QColor(acc.primary), QColor("#FFF7FB"), QColor(acc.border), QColor(acc.primary)
            )

        arc_rect = QRectF(5.5, 5.7, 21.0, 21.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(track_color, 2.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(arc_rect, -45 * 16, 270 * 16)

        if connected:
            span = 108 if standby else (195 if not muted else 270)
            p.setPen(QPen(arc_color, 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(arc_rect, (225 - span) * 16, span * 16)

        p.setPen(QPen(knob_border, 1.4))
        p.setBrush(knob_bg)
        p.drawEllipse(QPointF(cx, cy), 6.6, 6.6)

        angle_rad = math.radians(-50 if (connected and not standby) else -135)
        p.setPen(QPen(pointer_color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(
            QPointF(cx + math.cos(angle_rad) * 1.4, cy + math.sin(angle_rad) * 1.4),
            QPointF(cx + math.cos(angle_rad) * 5.0, cy + math.sin(angle_rad) * 5.0),
        )

        if muted and connected and not standby:
            p.setPen(QPen(QColor("#FFFFFF"), 3.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(7.2, 7.2), QPointF(24.8, 24.8))
            p.setPen(QPen(QColor("#E11D48"), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(7.2, 7.2), QPointF(24.8, 24.8))
        elif standby and connected:
            p.setPen(QPen(QColor("#FFFFFF"), 1.6))
            p.setBrush(QColor("#D8A1BC"))
            p.drawEllipse(QPointF(25.6, 25.6), 3.8, 3.8)
        elif not connected:
            p.setPen(QPen(QColor("#FFFFFF"), 1.6))
            p.setBrush(QColor("#B5ACB9"))
            p.drawEllipse(QPointF(25.6, 25.6), 3.6, 3.6)

        p.end()
        icon.addPixmap(pm)
    return icon


class TrayManager(QObject):
    """封装菜单栏 / 系统托盘图标、实时 Tooltip 与动态多机型右键快捷菜单。"""

    toggle_panel_requested = Signal()
    toggle_extra_requested = Signal()
    output_bit_toggled = Signal(int)
    output_mode_selected = Signal(str)
    fixed_0db_toggled = Signal(bool)
    input_selected = Signal(str)
    gain_selected = Signal(bool)
    output_level_selected = Signal(str)
    eq_selected = Signal(int)
    scene_called = Signal(int)
    mute_toggled = Signal()
    standby_toggled = Signal(bool)
    autostart_toggled = Signal(bool)
    reconnect_requested = Signal()
    demo_requested = Signal(str)
    quit_requested = Signal()

    def __init__(
        self,
        accent_key: str = DEFAULT_ACCENT,
        autostart_enabled: bool = False,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._accent_key = accent_key
        self._autostart_enabled = autostart_enabled
        self._panel_visible = False
        self._last_state: Any = None
        self._active_family: str = ""
        self._icon_key: Optional[tuple] = None

        self._click_guard = QTimer(self)
        self._click_guard.setSingleShot(True)
        self._click_guard.setInterval(140)

        self._tray = QSystemTrayIcon(self)
        self._tray.activated.connect(self._on_activated)

        self._menu = QMenu()
        self._menu.aboutToShow.connect(self._on_menu_about_to_show)
        self._build_menu()
        # Windows 绑定原生右键菜单；macOS 由 activated(Context) 弹出以避免左键被劫持
        if sys.platform != "darwin":
            self._tray.setContextMenu(self._menu)

        self._rebuild_device_submenus("dx1ii")
        self.apply_accent(accent_key)
        self._update_icon(connected=False, standby=False, muted=False)
        self._tray.setToolTip(f"{APP_NAME} v{__version__} · 未连接")

    def show(self) -> None:
        self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def geometry(self):
        return self._tray.geometry()

    def set_panel_visible(self, visible: bool) -> None:
        self._panel_visible = visible
        self._act_toggle_panel.setText("隐藏控制面板" if visible else "打开控制面板")

    def set_autostart_checked(self, enabled: bool) -> None:
        self._autostart_enabled = enabled
        blocked = self._act_autostart.blockSignals(True)
        self._act_autostart.setChecked(enabled)
        self._act_autostart.blockSignals(blocked)

    def apply_accent(self, accent_key: str) -> None:
        self._accent_key = get_accent(accent_key).key
        qss = build_stylesheet(self._accent_key)
        self._menu.setStyleSheet(qss)
        for sub in (
            self._menu_output,
            self._menu_input,
            self._menu_gain,
            self._menu_peq,
            self._menu_scene,
            self._menu_demo,
        ):
            sub.setStyleSheet(qss)
        self._icon_key = None
        if self._last_state is not None:
            self.update_state(self._last_state)
        else:
            self._update_icon(connected=False, standby=False, muted=False)

    def _build_menu(self) -> None:
        self._act_status = QAction(f"{APP_NAME} v{__version__} · 未连接", self._menu)
        self._act_status.setEnabled(False)
        self._menu.addAction(self._act_status)

        self._act_toggle_panel = QAction("打开控制面板", self._menu)
        self._act_toggle_panel.triggered.connect(self.toggle_panel_requested.emit)
        self._menu.addAction(self._act_toggle_panel)
        self._menu.addSeparator()

        self._menu_output = QMenu("输出路由", self._menu)
        self._menu.addMenu(self._menu_output)
        self._menu_input = QMenu("输入源", self._menu)
        self._menu.addMenu(self._menu_input)
        self._menu_gain = QMenu("耳机增益", self._menu)
        self._menu.addMenu(self._menu_gain)
        self._menu_peq = QMenu("机内 PEQ 预设", self._menu)
        self._menu.addMenu(self._menu_peq)
        self._menu_scene = QMenu("调用场景", self._menu)
        self._menu.addMenu(self._menu_scene)

        self._output_bit_actions: dict[int, QAction] = {}
        self._output_mode_actions: dict[str, QAction] = {}
        self._act_fixed_0db: Optional[QAction] = None
        self._input_actions: dict[str, QAction] = {}
        self._gain_actions: dict[Any, QAction] = {}
        self._eq_actions: dict[int, QAction] = {}
        self._scene_actions: dict[int, QAction] = {}

        self._menu.addSeparator()
        self._act_mute = QAction("静音", self._menu)
        self._act_mute.setCheckable(True)
        self._act_mute.triggered.connect(lambda _c=False: self.mute_toggled.emit())
        self._menu.addAction(self._act_mute)

        self._act_standby = QAction("进入待机", self._menu)
        self._act_standby.triggered.connect(self._on_standby_clicked)
        self._menu.addAction(self._act_standby)
        self._menu.addSeparator()

        self._act_extra = QAction("更多设置 (Extra)", self._menu)
        self._act_extra.triggered.connect(self.toggle_extra_requested.emit)
        self._menu.addAction(self._act_extra)

        # 多机型模拟预览子菜单
        self._menu_demo = QMenu("模拟设备预览", self._menu)
        for fam in SUPPORTED_FAMILIES:
            prof = DEVICE_PROFILES[fam]
            act = QAction(prof.model_name, self._menu_demo)
            act.triggered.connect(lambda _c=False, f=fam: self.demo_requested.emit(f))
            self._menu_demo.addAction(act)
        self._menu_demo.addSeparator()
        act_exit_demo = QAction("退出模拟（扫描真机）", self._menu_demo)
        act_exit_demo.triggered.connect(lambda: self.demo_requested.emit(""))
        self._menu_demo.addAction(act_exit_demo)
        self._menu.addMenu(self._menu_demo)

        self._act_autostart = QAction("开机自启动", self._menu)
        self._act_autostart.setCheckable(True)
        self._act_autostart.setChecked(self._autostart_enabled)
        self._act_autostart.triggered.connect(lambda checked: self.autostart_toggled.emit(bool(checked)))
        self._menu.addAction(self._act_autostart)

        self._act_reconnect = QAction("重新连接设备", self._menu)
        self._act_reconnect.triggered.connect(self.reconnect_requested.emit)
        self._menu.addAction(self._act_reconnect)
        self._menu.addSeparator()

        self._act_quit = QAction(f"退出 {APP_NAME}", self._menu)
        self._act_quit.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(self._act_quit)

    def _rebuild_device_submenus(self, family: str) -> None:
        if family == self._active_family:
            return
        self._active_family = family
        prof = get_device_profile(family)

        # 输出路由
        self._menu_output.clear()
        self._output_bit_actions.clear()
        self._output_mode_actions.clear()
        if prof.output_mode == "bitmask":
            for bit, label in ((OUTPUT_BIT_HP, "耳机 (HP)"), (OUTPUT_BIT_LO, "线路 (LO)"), (OUTPUT_BIT_OPT, "光纤 (OPT)")):
                act = QAction(label, self._menu_output)
                act.setCheckable(True)
                act.triggered.connect(lambda _c=False, b=bit: self.output_bit_toggled.emit(b))
                self._menu_output.addAction(act)
                self._output_bit_actions[bit] = act
        else:
            for opt in prof.output_options:
                act = QAction(f"{opt.label} ({opt.display_short})", self._menu_output)
                act.setCheckable(True)
                act.triggered.connect(lambda _c=False, v=str(opt.value): self.output_mode_selected.emit(v))
                self._menu_output.addAction(act)
                self._output_mode_actions[str(opt.value)] = act

        self._act_fixed_0db = None
        if prof.supports_fixed_0db:
            self._menu_output.addSeparator()
            act_fix = QAction("0 dB 固定输出" if family == "dx1ii" else "DAC 纯解码模式 (0 dB)", self._menu_output)
            act_fix.setCheckable(True)
            act_fix.triggered.connect(lambda checked: self.fixed_0db_toggled.emit(bool(checked)))
            self._menu_output.addAction(act_fix)
            self._act_fixed_0db = act_fix

        # 输入源
        self._menu_input.clear()
        self._input_actions.clear()
        for item in prof.input_options:
            act = QAction(item.label, self._menu_input)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, v=str(item.value): self.input_selected.emit(v))
            self._menu_input.addAction(act)
            self._input_actions[str(item.value)] = act

        # 增益 / 输出电平
        self._menu_gain.clear()
        self._gain_actions.clear()
        if prof.gain_kind == "output_level":
            self._menu_gain.setTitle("线路输出电平")
            for item in OUTPUT_LEVEL_OPTIONS:
                act = QAction(item.label, self._menu_gain)
                act.setCheckable(True)
                act.triggered.connect(lambda _c=False, v=str(item.value): self.output_level_selected.emit(v))
                self._menu_gain.addAction(act)
                self._gain_actions[str(item.value)] = act
        else:
            self._menu_gain.setTitle("耳机增益")
            for item in GAIN_OPTIONS:
                act = QAction(item.label, self._menu_gain)
                act.setCheckable(True)
                act.triggered.connect(lambda _c=False, v=bool(item.value): self.gain_selected.emit(v))
                self._menu_gain.addAction(act)
                self._gain_actions[bool(item.value)] = act

        # PEQ
        self._menu_peq.clear()
        self._eq_actions.clear()
        act_off = QAction("OFF (关闭)", self._menu_peq)
        act_off.setCheckable(True)
        act_off.triggered.connect(lambda: self.eq_selected.emit(0))
        self._menu_peq.addAction(act_off)
        self._eq_actions[0] = act_off
        for idx in range(1, prof.peq_slot_count + 1):
            act = QAction(f"EQ{idx}", self._menu_peq)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, i=idx: self.eq_selected.emit(i))
            self._menu_peq.addAction(act)
            self._eq_actions[idx] = act

        # 场景
        self._menu_scene.clear()
        self._scene_actions.clear()
        for item in SCENE_SLOT_OPTIONS[: prof.scene_count]:
            slot = int(item.value)
            act = QAction(item.label, self._menu_scene)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, s=slot: self.scene_called.emit(s))
            self._menu_scene.addAction(act)
            self._scene_actions[slot] = act

    def _on_menu_about_to_show(self) -> None:
        apply_win11_rounded_corners(self._menu, prefer_small=True)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Context:
            if sys.platform == "darwin":
                self._menu.popup(QCursor.pos())
            return
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self._click_guard.isActive():
                return
            self._click_guard.start()
            self.toggle_panel_requested.emit()

    def _on_standby_clicked(self) -> None:
        is_standby = bool(getattr(self._last_state, "standby", False)) if self._last_state else False
        self.standby_toggled.emit(not is_standby)

    def _update_icon(self, *, connected: bool, standby: bool, muted: bool) -> None:
        key = (self._accent_key, connected, standby, muted)
        if key == self._icon_key:
            return
        self._icon_key = key
        self._tray.setIcon(render_tray_icon(self._accent_key, connected=connected, standby=standby, muted=muted))

    def update_state(self, state: Any) -> None:
        self._last_state = state
        connected = bool(getattr(state, "connected", False))
        is_sim = bool(getattr(state, "is_simulated", False))
        family = str(getattr(state, "device_family", "dx1ii") or "dx1ii")
        if connected:
            self._rebuild_device_submenus(family)
        prof = get_device_profile(family)

        standby = bool(getattr(state, "standby", False))
        is_busy = bool(getattr(state, "is_device_busy", False))
        active = connected and not standby and not is_busy
        is_next = (family == "dx1ii" and str(getattr(state, "protocol_mode", "next")) == "next")

        output_mask = int(getattr(state, "output_mask", 0))
        output_mode_id = str(getattr(state, "output_mode_id", "") or "")
        fixed_0db = bool(getattr(state, "fixed_0db", False))
        is_muted = bool(getattr(state, "main_muted", False))

        self._update_icon(connected=connected, standby=standby, muted=is_muted)

        vol_text = str(getattr(state, "main_volume_text", "--.- dB"))
        sr_text = str(getattr(state, "sample_rate_text", "") or "").strip()
        fw_ver = str(getattr(state, "software_version", "") or "").strip()
        ver_part = f" (v{fw_ver.lstrip('vV')})" if fw_ver else ""
        sim_tag = " [模拟]" if is_sim else ""

        if not connected:
            self._tray.setToolTip(f"{APP_NAME} v{__version__} · 未连接")
            self._act_status.setText(f"{APP_NAME} v{__version__} · 未连接")
        elif standby:
            self._tray.setToolTip(f"{prof.short_name}{sim_tag} · 待机中")
            self._act_status.setText(f"{prof.model_name}{ver_part}{sim_tag} · 待机中")
        else:
            out_label = format_output_label(family, output_mask, output_mode_id)
            vol_part = "静音" if is_muted else vol_text
            parts = [f"{prof.short_name}{sim_tag}", out_label, vol_part]
            if sr_text and sr_text != "未锁定":
                parts.append(sr_text)
            self._tray.setToolTip(" · ".join(parts))
            self._act_status.setText(f"{prof.model_name}{ver_part}{sim_tag} · {out_label}")

        for menu in (self._menu_output, self._menu_input, self._menu_gain, self._menu_peq):
            menu.setEnabled(active)
        self._menu_scene.setEnabled(active and (is_next if family == "dx1ii" else True))
        self._act_mute.setEnabled(active)
        self._act_standby.setEnabled(connected and not is_busy)
        self._act_standby.setText("唤醒设备" if standby else "进入待机")

        if prof.output_mode == "bitmask":
            for bit, act in self._output_bit_actions.items():
                blocked = act.blockSignals(True)
                act.setChecked(bool(output_mask & bit))
                bit_ok = active and not (fixed_0db and bit == OUTPUT_BIT_HP)
                if bit == OUTPUT_BIT_OPT and not is_next:
                    bit_ok = False
                act.setEnabled(bit_ok)
                act.blockSignals(blocked)
        else:
            for oid, act in self._output_mode_actions.items():
                blocked = act.blockSignals(True)
                act.setChecked(oid == output_mode_id)
                act.setEnabled(active)
                act.blockSignals(blocked)

        if self._act_fixed_0db is not None:
            blocked = self._act_fixed_0db.blockSignals(True)
            checked = fixed_0db if family == "dx1ii" else (str(getattr(state, "line_mode", "preamp")) == "dac")
            self._act_fixed_0db.setChecked(checked)
            self._act_fixed_0db.setEnabled(active and (is_next if family == "dx1ii" else True))
            self._act_fixed_0db.blockSignals(blocked)

        cur_input = str(getattr(state, "input_source", "usb") or "usb")
        for val, act in self._input_actions.items():
            blocked = act.blockSignals(True)
            act.setChecked(cur_input == val)
            act.blockSignals(blocked)

        if prof.gain_kind == "output_level":
            cur_lvl = str(getattr(state, "output_level", "4V"))
            for val, act in self._gain_actions.items():
                blocked = act.blockSignals(True)
                act.setChecked(cur_lvl == val)
                act.blockSignals(blocked)
        else:
            hp_enabled = bool(getattr(state, "has_hp_output", True)) and not bool(getattr(state, "is_volume_fixed", False))
            high_gain = bool(getattr(state, "high_gain", False))
            self._menu_gain.setEnabled(active and hp_enabled)
            for val, act in self._gain_actions.items():
                blocked = act.blockSignals(True)
                act.setChecked(high_gain == val)
                act.blockSignals(blocked)

        eq_idx = int(getattr(state, "eq_index", 0) or 0)
        peq_names: Sequence[str] = getattr(state, "peq_names", ()) or ()
        for idx, act in self._eq_actions.items():
            if idx == 0:
                act.setText("OFF (关闭)")
            else:
                rn = str(peq_names[idx - 1]).strip() if len(peq_names) >= idx else ""
                act.setText(f"EQ{idx} · {rn}" if rn else f"EQ{idx}")
            blocked = act.blockSignals(True)
            act.setChecked(eq_idx == idx)
            act.blockSignals(blocked)

        cur_scene = getattr(state, "current_scene", None)
        for slot, act in self._scene_actions.items():
            blocked = act.blockSignals(True)
            act.setChecked(cur_scene == slot)
            act.blockSignals(blocked)

        blocked = self._act_mute.blockSignals(True)
        self._act_mute.setChecked(is_muted)
        self._act_mute.setText("取消静音" if is_muted else "静音")
        self._act_mute.blockSignals(blocked)
