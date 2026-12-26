"""系统托盘矢量图标绘制与 G-Helper 风格高频快捷菜单管理。"""

from __future__ import annotations

import math
from typing import Any, Optional, Sequence

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .constants import (
    DEVICE_MODEL_NAME,
    DEVICE_SHORT_NAME,
    GAIN_OPTIONS,
    INPUT_OPTIONS,
    OUTPUT_BIT_HP,
    OUTPUT_BIT_LO,
    OUTPUT_BIT_OPT,
    SCENE_SLOT_OPTIONS,
    format_output_mask,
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
    """绘制白底粉重点色高 DPI 矢量 DAC 旋钮图标（兼容浅/深色任务栏与 100%–200% DPI 缩放）。"""
    acc = get_accent(accent_key)
    icon = QIcon()

    for size in (16, 20, 24, 32, 48, 64):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        s = float(size)
        p.scale(s / 32.0, s / 32.0)

        # 纯白圆角底板 + 细腻粉灰描边（浅色任务栏上轮廓依然清透锐利不融边）
        bg_rect = QRectF(1.4, 1.4, 29.2, 29.2)
        border_col = QColor("#E2C6D8" if (connected and not standby) else "#D9CEDC")
        p.setPen(QPen(border_col, 1.5))
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(bg_rect, 7.6, 7.6)

        # DAC 外弧与中心旋钮配色（白底粉重点色）
        cx, cy = 16.0, 16.2
        if not connected:
            track_color = QColor("#ECE6EE")
            arc_color = QColor("#C6BCCB")
            knob_bg = QColor("#F7F4F8")
            knob_border = QColor("#D5CBD9")
            pointer_color = QColor("#A69BAE")
        elif standby:
            track_color = QColor("#F3E8EF")
            arc_color = QColor("#DDA2BD")
            knob_bg = QColor("#FDF7FA")
            knob_border = QColor("#E4C3D4")
            pointer_color = QColor("#C986A5")
        elif muted:
            track_color = QColor("#FDE6EA")
            arc_color = QColor("#E11D48")
            knob_bg = QColor("#FFF5F7")
            knob_border = QColor("#F9A8B8")
            pointer_color = QColor("#E11D48")
        else:
            track_color = QColor("#F7DFEC")
            arc_color = QColor(acc.primary)
            knob_bg = QColor("#FFF7FB")
            knob_border = QColor(acc.border)
            pointer_color = QColor(acc.primary)

        # 底部 270° 音量槽弧
        arc_rect = QRectF(5.5, 5.7, 21.0, 21.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(track_color, 2.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(arc_rect, -45 * 16, 270 * 16)

        # 激活樱花粉音量弧
        if connected:
            span = 108 if standby else (195 if not muted else 270)
            p.setPen(QPen(arc_color, 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(arc_rect, (225 - span) * 16, span * 16)

        # 中心精致瓷白旋钮
        p.setPen(QPen(knob_border, 1.4))
        p.setBrush(knob_bg)
        p.drawEllipse(QPointF(cx, cy), 6.6, 6.6)

        # 旋钮粉色刻度指针
        angle_rad = math.radians(-50 if (connected and not standby) else -135)
        p.setPen(QPen(pointer_color, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(
            QPointF(cx + math.cos(angle_rad) * 1.4, cy + math.sin(angle_rad) * 1.4),
            QPointF(cx + math.cos(angle_rad) * 5.0, cy + math.sin(angle_rad) * 5.0),
        )

        # 静音斜杠与状态角标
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


def _format_volume_fallback(raw: int) -> str:
    """将 0..990 原始音量格式化为 dB 文本（供无 protocol 依赖时的回退）。"""
    clamped = max(0, min(990, int(raw)))
    if clamped <= 890:
        snapped = round(clamped / 10) * 10
        db = -99.0 + snapped / 10.0
    else:
        snapped = 890 + round((clamped - 890) / 5) * 5
        db = -10.0 + (snapped - 890) / 10.0
    if abs(db) < 0.05:
        db = 0.0
    return f"{db:.1f} dB"


class TrayManager(QObject):
    """封装系统托盘图标、实时 Tooltip 与右键高频快捷菜单。"""

    toggle_panel_requested = Signal()
    toggle_extra_requested = Signal()
    output_bit_toggled = Signal(int)
    fixed_0db_toggled = Signal(bool)
    input_selected = Signal(str)
    gain_selected = Signal(bool)
    eq_selected = Signal(int)
    scene_called = Signal(int)
    mute_toggled = Signal()
    standby_toggled = Signal(bool)
    autostart_toggled = Signal(bool)
    reconnect_requested = Signal()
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
        self._icon_key: Optional[tuple] = None

        # 防止快速双击误触发两次切换
        self._click_guard = QTimer(self)
        self._click_guard.setSingleShot(True)
        self._click_guard.setInterval(140)

        self._tray = QSystemTrayIcon(self)
        self._tray.activated.connect(self._on_activated)

        self._menu = QMenu()
        self._menu.aboutToShow.connect(self._on_menu_about_to_show)
        self._build_menu()
        self._tray.setContextMenu(self._menu)

        self.apply_accent(accent_key)
        self._update_icon(connected=False, standby=False, muted=False)
        self._tray.setToolTip(f"{DEVICE_SHORT_NAME} · 未连接")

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
        ):
            sub.setStyleSheet(qss)
        self._icon_key = None
        if self._last_state is not None:
            self.update_state(self._last_state)
        else:
            self._update_icon(connected=False, standby=False, muted=False)

    def _build_menu(self) -> None:
        self._act_status = QAction(f"{DEVICE_MODEL_NAME} · 未连接", self._menu)
        self._act_status.setEnabled(False)
        self._menu.addAction(self._act_status)

        self._act_toggle_panel = QAction("打开控制面板", self._menu)
        self._act_toggle_panel.triggered.connect(self.toggle_panel_requested.emit)
        self._menu.addAction(self._act_toggle_panel)

        self._menu.addSeparator()

        # 输出路由子菜单
        self._menu_output = QMenu("输出路由", self._menu)
        self._output_actions: dict[int, QAction] = {}
        for bit, label in (
            (OUTPUT_BIT_HP, "耳机 (HP)"),
            (OUTPUT_BIT_LO, "线路 (LO)"),
            (OUTPUT_BIT_OPT, "光纤 (OPT)"),
        ):
            act = QAction(label, self._menu_output)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, b=bit: self.output_bit_toggled.emit(b))
            self._menu_output.addAction(act)
            self._output_actions[bit] = act

        self._menu_output.addSeparator()
        self._act_fixed_0db = QAction("0 dB 固定输出", self._menu_output)
        self._act_fixed_0db.setCheckable(True)
        self._act_fixed_0db.triggered.connect(lambda checked: self.fixed_0db_toggled.emit(bool(checked)))
        self._menu_output.addAction(self._act_fixed_0db)
        self._menu.addMenu(self._menu_output)

        # 输入源子菜单
        self._menu_input = QMenu("输入源", self._menu)
        self._input_actions: dict[str, QAction] = {}
        for item in INPUT_OPTIONS:
            act = QAction(item.label, self._menu_input)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, v=item.value: self.input_selected.emit(v))
            self._menu_input.addAction(act)
            self._input_actions[item.value] = act
        self._menu.addMenu(self._menu_input)

        # 耳机增益子菜单
        self._menu_gain = QMenu("耳机增益", self._menu)
        self._gain_actions: dict[bool, QAction] = {}
        for item in GAIN_OPTIONS:
            act = QAction(item.label, self._menu_gain)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, v=item.value: self.gain_selected.emit(bool(v)))
            self._menu_gain.addAction(act)
            self._gain_actions[bool(item.value)] = act
        self._menu.addMenu(self._menu_gain)

        # 机内 PEQ 子菜单
        self._menu_peq = QMenu("机内 PEQ 预设", self._menu)
        self._eq_actions: dict[int, QAction] = {}
        for idx, default_name in ((0, "OFF (关闭)"), (1, "EQ1"), (2, "EQ2"), (3, "EQ3")):
            act = QAction(default_name, self._menu_peq)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, i=idx: self.eq_selected.emit(i))
            self._menu_peq.addAction(act)
            self._eq_actions[idx] = act
        self._menu.addMenu(self._menu_peq)

        # 场景 C1/C2/C3 呼叫子菜单
        self._menu_scene = QMenu("调用场景", self._menu)
        self._scene_actions: dict[int, QAction] = {}
        for item in SCENE_SLOT_OPTIONS:
            act = QAction(item.label, self._menu_scene)
            act.setCheckable(True)
            act.triggered.connect(lambda _c=False, s=int(item.value): self.scene_called.emit(s))
            self._menu_scene.addAction(act)
            self._scene_actions[int(item.value)] = act
        self._menu.addMenu(self._menu_scene)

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

        self._act_autostart = QAction("开机自启动", self._menu)
        self._act_autostart.setCheckable(True)
        self._act_autostart.setChecked(self._autostart_enabled)
        self._act_autostart.triggered.connect(lambda checked: self.autostart_toggled.emit(bool(checked)))
        self._menu.addAction(self._act_autostart)

        self._act_reconnect = QAction("重新连接设备", self._menu)
        self._act_reconnect.triggered.connect(self.reconnect_requested.emit)
        self._menu.addAction(self._act_reconnect)

        self._menu.addSeparator()

        self._act_quit = QAction("退出 DX1 II Helper", self._menu)
        self._act_quit.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(self._act_quit)

    def _on_menu_about_to_show(self) -> None:
        apply_win11_rounded_corners(self._menu, prefer_small=True)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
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
        self._tray.setIcon(
            render_tray_icon(
                self._accent_key,
                connected=connected,
                standby=standby,
                muted=muted,
            )
        )

    def update_state(self, state: Any) -> None:
        """根据最新 DeviceState 更新托盘图标、Tooltip 和右键快捷菜单状态。"""
        self._last_state = state
        connected = bool(getattr(state, "connected", False))
        standby = bool(getattr(state, "standby", False))
        is_busy = bool(getattr(state, "is_device_busy", False))
        active = connected and not standby and not is_busy
        is_next = str(getattr(state, "protocol_mode", "next") or "next") == "next"

        output_mask = int(getattr(state, "output_mask", 0))
        fixed_0db = bool(getattr(state, "fixed_0db", False))
        is_muted = bool(getattr(state, "main_muted", False))

        self._update_icon(connected=connected, standby=standby, muted=is_muted)

        # 计算当前主音量文本
        vol_text = self._extract_volume_text(state)
        sample_rate_text = self._extract_sample_rate_text(state)
        fw_ver = str(getattr(state, "software_version", "") or "").strip()
        ver_part = f" (v{fw_ver.lstrip('vV')})" if fw_ver else ""

        # 更新托盘悬停 Tooltip
        if not connected:
            self._tray.setToolTip(f"{DEVICE_SHORT_NAME} · 未连接")
            self._act_status.setText(f"{DEVICE_MODEL_NAME} · 未连接")
        elif standby:
            self._tray.setToolTip(f"{DEVICE_SHORT_NAME} · 待机中")
            self._act_status.setText(f"{DEVICE_MODEL_NAME}{ver_part} · 待机中")
        else:
            out_label = format_output_mask(output_mask)
            vol_part = "静音" if is_muted else vol_text
            parts = [DEVICE_SHORT_NAME, out_label, vol_part]
            if sample_rate_text:
                parts.append(sample_rate_text)
            self._tray.setToolTip(" · ".join(parts))
            self._act_status.setText(f"{DEVICE_MODEL_NAME}{ver_part} · {out_label}")

        # 启用/禁用硬件控制菜单项
        for menu in (
            self._menu_output,
            self._menu_input,
            self._menu_gain,
            self._menu_peq,
        ):
            menu.setEnabled(active)
        self._menu_scene.setEnabled(active and is_next)
        self._act_mute.setEnabled(active)
        self._act_standby.setEnabled(connected and not is_busy)
        self._act_standby.setText("唤醒设备" if standby else "进入待机")

        # 同步输出路由勾选状态
        for bit, act in self._output_actions.items():
            blocked = act.blockSignals(True)
            act.setChecked(bool(output_mask & bit))
            bit_ok = active and not (fixed_0db and bit == OUTPUT_BIT_HP)
            if bit == OUTPUT_BIT_OPT and not is_next:
                bit_ok = False
            act.setEnabled(bit_ok)
            act.blockSignals(blocked)

        blocked = self._act_fixed_0db.blockSignals(True)
        self._act_fixed_0db.setChecked(fixed_0db)
        self._act_fixed_0db.setEnabled(active and is_next)
        self._act_fixed_0db.blockSignals(blocked)

        # 同步输入源
        cur_input = str(getattr(state, "input_source", getattr(state, "input", "usb")) or "usb")
        for val, act in self._input_actions.items():
            blocked = act.blockSignals(True)
            act.setChecked(cur_input == val)
            act.blockSignals(blocked)

        # 同步耳机增益
        hp_enabled = bool(output_mask & OUTPUT_BIT_HP) and not fixed_0db
        high_gain = bool(getattr(state, "high_gain", False))
        self._menu_gain.setEnabled(active and hp_enabled)
        for val, act in self._gain_actions.items():
            blocked = act.blockSignals(True)
            act.setChecked(high_gain == val)
            act.blockSignals(blocked)

        # 同步机内 PEQ 名称与选中槽位
        eq_idx = int(getattr(state, "eq_index", 0) or 0)
        peq_names: Sequence[str] = getattr(state, "peq_names", ()) or ()
        for idx, act in self._eq_actions.items():
            if idx == 0:
                act.setText("OFF (关闭)")
            else:
                raw_name = peq_names[idx - 1] if len(peq_names) >= idx else ""
                clean_name = str(raw_name).strip()
                act.setText(f"EQ{idx} · {clean_name}" if clean_name else f"EQ{idx}")
            blocked = act.blockSignals(True)
            act.setChecked(eq_idx == idx)
            act.blockSignals(blocked)

        # 同步场景高亮
        cur_scene = getattr(state, "current_scene", getattr(state, "scene_index", None))
        for slot, act in self._scene_actions.items():
            blocked = act.blockSignals(True)
            act.setChecked(cur_scene == slot)
            act.blockSignals(blocked)

        # 同步静音勾选
        blocked = self._act_mute.blockSignals(True)
        self._act_mute.setChecked(is_muted)
        self._act_mute.setText("取消静音" if is_muted else "静音")
        self._act_mute.blockSignals(blocked)

    @staticmethod
    def _extract_volume_text(state: Any) -> str:
        if bool(getattr(state, "fixed_0db", False)):
            return "0.0 dB FIXED"
        for attr in ("main_volume_text", "active_volume_text"):
            vol_str = getattr(state, attr, None)
            if isinstance(vol_str, str) and vol_str:
                return vol_str
        raw = getattr(state, "main_volume_raw", getattr(state, "active_volume_raw", None))
        if raw is None:
            target = str(getattr(state, "control_target", "analog"))
            output_mask = int(getattr(state, "output_mask", 0))
            if target == "opt":
                raw = getattr(state, "opt_volume", 0)
            elif (output_mask & OUTPUT_BIT_HP) and (output_mask & OUTPUT_BIT_LO):
                raw = getattr(state, "lo_hp_volume", getattr(state, "hp_volume", 0))
            elif output_mask & OUTPUT_BIT_HP:
                raw = getattr(state, "hp_volume", 0)
            elif output_mask & OUTPUT_BIT_LO:
                raw = getattr(state, "lo_volume", 0)
            else:
                raw = getattr(state, "opt_volume", 0)
        return _format_volume_fallback(int(raw or 0))

    @staticmethod
    def _extract_sample_rate_text(state: Any) -> str:
        val = getattr(state, "sample_rate_text", None)
        if isinstance(val, str) and val.strip():
            return val.strip()
        fmt = str(getattr(state, "sample_format", "") or "").strip()
        sr = getattr(state, "sample_rate", None)
        if fmt and sr:
            return f"{fmt} {sr}"
        return fmt
