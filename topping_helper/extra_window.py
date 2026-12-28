"""G-Helper 风格 Topping-Helper 多机型高级设置 (Extra) 侧边扩展悬浮窗（macOS / Windows 双平台适配）。"""

from __future__ import annotations

import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .constants import (
    AUTO_SCREEN_OFF_OPTIONS,
    AUTO_STANDBY_LABELS,
    AUTO_STANDBY_OPTIONS,
    BALANCE_MAX,
    BALANCE_MIN,
    BLUETOOTH_MODE_OPTIONS,
    BRIGHTNESS_OPTIONS,
    CYCLE_RANGE_GROUPS,
    DEVICE_MODEL_NAME,
    DEVICE_PROFILES,
    DEVICE_UI_STATE_LABELS,
    DIALOG_TEXTS,
    DISPLAY_MODE_OPTIONS,
    EXTRA_TAB_ITEMS,
    HOME_PAGE_OPTIONS,
    KNOB_ACTION_OPTIONS,
    KNOB_ACTION_TOOLTIPS,
    OPT_INPUT_MODE_OPTIONS,
    PCM_FILTERS,
    POLARITY_OPTIONS,
    POWER_TRIGGER_OPTIONS,
    PROTOCOL_MODE_LABELS,
    REMOTE_ARROW_OPTIONS,
    REMOTE_MUTE_OPTIONS,
    SUPPORTED_FAMILIES,
    TOOLTIPS,
    UAC_MODE_OPTIONS,
    VOLUME_STEP_OPTIONS,
    CycleGroupSpec,
    can_toggle_cycle_bit,
    count_mask_bits,
    format_balance,
    get_device_profile,
    get_pcm_filter,
)
from .theme import COLORS, DEFAULT_ACCENT, get_accent, get_mono_font
from .widgets import (
    AccentCheckBox,
    AccentSlider,
    FramelessCardWindow,
    PillButton,
    SectionCard,
    SegmentedControl,
    SettingRow,
    StatusDot,
    ToggleSwitch,
    make_vector_icon,
    refresh_widget_style,
)

_USB_ONLY_KNOB_ACTIONS = frozenset({"mediaPlayPause", "mediaPrevious", "mediaNext", "play_pause", "previous_track", "next_track"})


def _make_warning_icon(color: str = COLORS["danger"], size: int = 18) -> QIcon:
    icon = QIcon()
    for scale in (1, 2):
        pm = QPixmap(size * scale, size * scale)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(float(scale))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = QColor(color)
        p.setPen(QPen(col, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.scale(size / 16.0, size / 16.0)
        tri = QPainterPath()
        tri.moveTo(8.0, 2.0)
        tri.lineTo(14.2, 13.4)
        tri.lineTo(1.8, 13.4)
        tri.closeSubpath()
        p.drawPath(tri)
        p.drawLine(QPointF(8.0, 5.8), QPointF(8.0, 9.4))
        p.setBrush(col)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(8.0, 11.4), 0.9, 0.9)
        p.end()
        icon.addPixmap(pm)
    return icon


def _make_play_icon(color: str = COLORS["text_primary"], size: int = 12) -> QIcon:
    icon = QIcon()
    for scale in (1, 2):
        pm = QPixmap(size * scale, size * scale)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(float(scale))
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.scale(size / 16.0, size / 16.0)
        tri = QPainterPath()
        tri.moveTo(4.6, 2.8)
        tri.lineTo(13.0, 8.0)
        tri.lineTo(4.6, 13.2)
        tri.closeSubpath()
        p.drawPath(tri)
        p.end()
        icon.addPixmap(pm)
    return icon


def _make_divider(parent: QWidget) -> QFrame:
    line = QFrame(parent)
    line.setProperty("divider", True)
    line.setFixedHeight(1)
    return line


class _StyledComboBox(QComboBox):
    def __init__(self, accent_key: str = DEFAULT_ACCENT, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._accent_key = accent_key
        self.setStyleSheet("QComboBox::down-arrow { width: 0px; height: 0px; border: none; image: none; }")

    def set_accent(self, accent_key: str) -> None:
        self._accent_key = get_accent(accent_key).key
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            color = QColor(COLORS["text_disabled"])
        elif self.underMouse() or self.view().isVisible():
            color = QColor(get_accent(self._accent_key).primary)
        else:
            color = QColor(COLORS["text_secondary"])
        p.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        cx, cy = self.width() - 13.0, self.height() / 2.0
        p.drawLine(QPointF(cx - 3.6, cy - 1.6), QPointF(cx, cy + 2.0))
        p.drawLine(QPointF(cx, cy + 2.0), QPointF(cx + 3.6, cy - 1.6))
        p.end()


class _BalanceControlRow(QWidget):
    balance_committed = Signal(int)

    def __init__(self, title: str, *, accent_key: str = DEFAULT_ACCENT, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._value = 0
        self._pending_value: Optional[int] = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(55)
        self._debounce.timeout.connect(self._flush_pending)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(5)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        self._lbl_title = QLabel(title, self)
        self._lbl_title.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px; font-weight: 500;")
        top.addWidget(self._lbl_title)
        self._lbl_hint = QLabel("", self)
        self._lbl_hint.setProperty("role", "muted")
        self._lbl_hint.hide()
        top.addWidget(self._lbl_hint)
        top.addStretch(1)

        self._lbl_value = QLabel(format_balance(0), self)
        self._lbl_value.setProperty("role", "badge")
        self._lbl_value.setFont(get_mono_font(9, bold=True))
        self._lbl_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_value.setMinimumWidth(98)
        top.addWidget(self._lbl_value)

        self._btn_reset = QPushButton("归零", self)
        self._btn_reset.setProperty("role", "mini")
        self._btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_reset.setFixedHeight(22)
        self._btn_reset.setMinimumWidth(42)
        self._btn_reset.setToolTip(TOOLTIPS["balance_reset"])
        self._btn_reset.clicked.connect(self._on_reset_clicked)
        top.addWidget(self._btn_reset)
        root.addLayout(top)

        mid = QHBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(6)
        self._btn_left = QPushButton("L", self)
        self._btn_left.setProperty("role", "mini")
        self._btn_left.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_left.setFixedSize(26, 22)
        self._btn_left.clicked.connect(lambda: self._step(-1))
        mid.addWidget(self._btn_left)

        self._slider = AccentSlider(BALANCE_MIN, BALANCE_MAX, 0, accent_key=accent_key, center_zero=True, wheel_step=1, parent=self)
        self._slider.user_value_changed.connect(self._on_slider_user_changed)
        self._slider.dragging_changed.connect(self._on_dragging_changed)
        mid.addWidget(self._slider, 1)

        self._btn_right = QPushButton("R", self)
        self._btn_right.setProperty("role", "mini")
        self._btn_right.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_right.setFixedSize(26, 22)
        self._btn_right.clicked.connect(lambda: self._step(1))
        mid.addWidget(self._btn_right)
        root.addLayout(mid)

        scale_row = QHBoxLayout()
        scale_row.setContentsMargins(32, 0, 32, 0)
        for text, align in (("L 19 (-9.5dB)", Qt.AlignmentFlag.AlignLeft), ("0 居中", Qt.AlignmentFlag.AlignCenter), ("R 19 (+9.5dB)", Qt.AlignmentFlag.AlignRight)):
            lbl = QLabel(text, self)
            lbl.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 10px;")
            lbl.setAlignment(align)
            scale_row.addWidget(lbl, 1)
        root.addLayout(scale_row)
        self._refresh_visuals()

    def set_title(self, text: str) -> None:
        self._lbl_title.setText(text)

    def set_accent(self, accent_key: str) -> None:
        self._slider.set_accent(accent_key)
        refresh_widget_style(self._lbl_value)

    def set_hint(self, text: str) -> None:
        self._lbl_hint.setText(text)
        self._lbl_hint.setVisible(bool(text))

    def set_balance_silently(self, value: int) -> None:
        if self._slider.is_dragging() or self._debounce.isActive():
            return
        clamped = max(BALANCE_MIN, min(BALANCE_MAX, int(value)))
        self._value = clamped
        self._slider.set_value_silently(clamped)
        self._refresh_visuals()

    def set_interactive(self, enabled: bool) -> None:
        self._slider.setEnabled(enabled)
        self._refresh_visuals(control_enabled=enabled)

    def _refresh_visuals(self, *, control_enabled: Optional[bool] = None) -> None:
        enabled = self._slider.isEnabled() if control_enabled is None else control_enabled
        self._lbl_value.setText(format_balance(self._value))
        self._lbl_value.setProperty("role", "badgeAccent" if self._value != 0 else "badge")
        refresh_widget_style(self._lbl_value)
        self._btn_reset.setEnabled(enabled and self._value != 0)
        self._btn_left.setEnabled(enabled and self._value > BALANCE_MIN)
        self._btn_right.setEnabled(enabled and self._value < BALANCE_MAX)

    def _on_slider_user_changed(self, value: int) -> None:
        self._value = value
        self._pending_value = value
        self._refresh_visuals()
        if not self._debounce.isActive():
            self._debounce.start()

    def _on_dragging_changed(self, dragging: bool) -> None:
        if not dragging and self._pending_value is not None:
            self._debounce.stop()
            self._flush_pending()

    def _flush_pending(self) -> None:
        if self._pending_value is None:
            return
        val = self._pending_value
        self._pending_value = None
        self.balance_committed.emit(val)

    def _step(self, delta: int) -> None:
        nxt = max(BALANCE_MIN, min(BALANCE_MAX, self._value + delta))
        if nxt == self._value:
            return
        self._debounce.stop()
        self._pending_value = None
        self._value = nxt
        self._slider.set_value_silently(nxt)
        self._refresh_visuals()
        self.balance_committed.emit(nxt)

    def _on_reset_clicked(self) -> None:
        if self._value == 0:
            return
        self._debounce.stop()
        self._pending_value = None
        self._value = 0
        self._slider.set_value_silently(0)
        self._refresh_visuals()
        self.balance_committed.emit(0)


class FactoryResetDialog(FramelessCardWindow):
    def __init__(self, *, show_peq_option: bool = True, accent_key: str = DEFAULT_ACCENT, parent: Optional[QWidget] = None) -> None:
        super().__init__(accent_key=accent_key, corner_radius=12, draggable=True, stay_on_top=True, parent=parent)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setFixedWidth(366)
        self.confirmed = False
        self.include_peq = False

        self.root_layout.setContentsMargins(16, 14, 16, 14)
        self.root_layout.setSpacing(10)

        title_row = QHBoxLayout()
        title_row.setSpacing(7)
        icon_lbl = QLabel(self)
        icon_lbl.setPixmap(_make_warning_icon(COLORS["danger"], 18).pixmap(18, 18))
        title_row.addWidget(icon_lbl)
        title_lbl = QLabel(DIALOG_TEXTS["factory_reset_title"], self)
        title_lbl.setStyleSheet(f"color: {COLORS['danger_text']}; font-size: 13.5px; font-weight: 700;")
        title_row.addWidget(title_lbl)
        title_row.addStretch(1)
        self.root_layout.addLayout(title_row)

        warn_banner = QLabel(DIALOG_TEXTS["factory_reset_warning"], self)
        warn_banner.setWordWrap(True)
        warn_banner.setStyleSheet(
            f"background-color: {COLORS['danger_soft']}; border: 1px solid {COLORS['danger_border']};"
            f" border-radius: 8px; padding: 8px 10px; color: {COLORS['danger_text']}; font-size: 11.5px; font-weight: 600;"
        )
        self.root_layout.addWidget(warn_banner)

        body_lbl = QLabel(DIALOG_TEXTS["factory_reset_body"], self)
        body_lbl.setWordWrap(True)
        body_lbl.setProperty("role", "secondary")
        self.root_layout.addWidget(body_lbl)

        self._peq_frame = QFrame(self)
        self._peq_frame.setProperty("subcard", True)
        peq_layout = QVBoxLayout(self._peq_frame)
        peq_layout.setContentsMargins(11, 9, 11, 9)
        peq_layout.setSpacing(4)
        self._chk_peq = AccentCheckBox("同时重置机内 PEQ 预设", checked=False, accent_key=accent_key, parent=self._peq_frame)
        self._chk_peq.toggled.connect(self._on_peq_toggled)
        peq_layout.addWidget(self._chk_peq)
        self._lbl_peq_warn = QLabel("未勾选时将保留设备中已保存的自定义 PEQ 调音曲线。", self._peq_frame)
        self._lbl_peq_warn.setWordWrap(True)
        self._lbl_peq_warn.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11px; padding-left: 22px;")
        peq_layout.addWidget(self._lbl_peq_warn)
        self._peq_frame.setVisible(show_peq_option)
        self.root_layout.addWidget(self._peq_frame)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        btn_cancel = QPushButton(DIALOG_TEXTS["factory_reset_cancel"], self)
        btn_cancel.setProperty("role", "ghost")
        btn_cancel.setMinimumHeight(30)
        btn_cancel.setDefault(True)
        btn_cancel.clicked.connect(self._on_cancel)
        btn_row.addWidget(btn_cancel)

        self._btn_confirm = QPushButton(DIALOG_TEXTS["factory_reset_confirm"], self)
        self._btn_confirm.setProperty("role", "danger")
        self._btn_confirm.setMinimumHeight(30)
        self._btn_confirm.clicked.connect(self._on_confirm)
        btn_row.addWidget(self._btn_confirm)
        self.root_layout.addLayout(btn_row)
        self.adjustSize()

    def _on_peq_toggled(self, checked: bool) -> None:
        if checked:
            self._lbl_peq_warn.setText("注意：将永久清空设备内保存的自定义调音曲线，且无法撤销！")
            self._btn_confirm.setText("确认恢复出厂并清除 PEQ")
        else:
            self._lbl_peq_warn.setText("未勾选时将保留设备中已保存的自定义 PEQ 调音曲线。")
            self._btn_confirm.setText(DIALOG_TEXTS["factory_reset_confirm"])
        self.adjustSize()

    def _on_confirm(self) -> None:
        self.confirmed = True
        self.include_peq = self._chk_peq.isChecked()
        self.close()

    def _on_cancel(self) -> None:
        self.confirmed = False
        self.include_peq = False
        self.close()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._on_cancel()
            return
        super().keyPressEvent(event)

    @classmethod
    def ask(cls, *, show_peq_option: bool = True, accent_key: str = DEFAULT_ACCENT, parent: Optional[QWidget] = None) -> Tuple[bool, bool]:
        from PySide6.QtCore import QEventLoop

        dlg = cls(show_peq_option=show_peq_option, accent_key=accent_key, parent=parent)
        if parent is not None and parent.isVisible():
            center = parent.frameGeometry().center()
            dlg.move(center.x() - dlg.width() // 2, center.y() - dlg.height() // 2)
        loop = QEventLoop(dlg)
        orig_close = dlg.closeEvent

        def _on_close(ev) -> None:
            orig_close(ev)
            loop.quit()

        dlg.closeEvent = _on_close  # type: ignore[method-assign]
        dlg.destroyed.connect(loop.quit)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        loop.exec()
        res = (dlg.confirmed, dlg.include_peq)
        dlg.deleteLater()
        return res


class ExtraWindow(FramelessCardWindow):
    """Topping-Helper 多机型侧边扩展高级设置窗。"""

    visibility_changed = Signal(bool)
    demo_requested = Signal(str)

    PANEL_WIDTH = 416
    PANEL_HEIGHT = 600
    ATTACH_GAP = 8

    def __init__(self, controller: Any = None, accent_key: str = DEFAULT_ACCENT, parent: Optional[QWidget] = None) -> None:
        super().__init__(accent_key=accent_key, corner_radius=12, draggable=True, stay_on_top=True, parent=parent)
        self._controller = controller
        self._state: Any = None
        self._active_family: str = ""
        self._anchor_rect: Optional[QRect] = None
        self._syncing_ui = False
        self._modal_open = False

        self._cycle_count_labels: Dict[str, QLabel] = {}
        self._cycle_buttons: Dict[str, List[Tuple[int, PillButton]]] = {}

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(130)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.setFixedWidth(self.PANEL_WIDTH)
        self.setMinimumHeight(520)
        self.resize(self.PANEL_WIDTH, self.PANEL_HEIGHT)

        self._build_ui()
        self._apply_device_profile("dx1ii")
        self.apply_accent(accent_key)

        initial_state = getattr(controller, "state", None) if controller is not None else None
        if initial_state is not None:
            self.update_state(initial_state)

    def _build_ui(self) -> None:
        self.root_layout.setContentsMargins(12, 10, 12, 10)
        self.root_layout.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        self._lbl_header_icon = QLabel(self)
        self._lbl_header_icon.setFixedSize(16, 16)
        header.addWidget(self._lbl_header_icon)
        title = QLabel("更多设置", self)
        title.setProperty("role", "title")
        header.addWidget(title)
        self._lbl_extra_badge = QLabel("EXTRA", self)
        self._lbl_extra_badge.setProperty("role", "badgeAccent")
        header.addWidget(self._lbl_extra_badge)
        header.addStretch(1)
        self._lbl_proto_badge = QLabel("未连接", self)
        self._lbl_proto_badge.setProperty("role", "badge")
        header.addWidget(self._lbl_proto_badge)
        self._btn_close = QPushButton(self)
        self._btn_close.setProperty("role", "icon")
        self._btn_close.setFixedSize(26, 26)
        self._btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_close.clicked.connect(self.hide)
        header.addWidget(self._btn_close)
        self.root_layout.addLayout(header)

        self._tab_bar = SegmentedControl(
            [(item.value, item.label) for item in EXTRA_TAB_ITEMS],
            accent_key=self.accent_key,
            compact=True,
            parent=self,
        )
        self._tab_bar.set_value("audio", emit=False)
        self._tab_bar.selection_changed.connect(lambda v: self.select_tab(str(v)))
        self.root_layout.addWidget(self._tab_bar)

        self._status_banner = QFrame(self)
        self._status_banner.setProperty("subcard", True)
        bl = QHBoxLayout(self._status_banner)
        bl.setContentsMargins(9, 5, 9, 5)
        bl.setSpacing(6)
        self._banner_dot = StatusDot(COLORS["warning"], size=7, parent=self._status_banner)
        bl.addWidget(self._banner_dot)
        self._lbl_banner = QLabel("", self._status_banner)
        self._lbl_banner.setProperty("role", "secondary")
        self._lbl_banner.setWordWrap(True)
        bl.addWidget(self._lbl_banner, 1)
        self._status_banner.hide()
        self.root_layout.addWidget(self._status_banner)

        self._stack = QStackedWidget(self)
        self._tab_index_map: Dict[str, int] = {}
        for idx, (key, page) in enumerate((
            ("audio", self._build_audio_page()),
            ("display", self._build_display_page()),
            ("controls", self._build_controls_page()),
            ("cycle", self._build_cycle_page()),
            ("device", self._build_device_page()),
        )):
            self._tab_index_map[key] = idx
            self._stack.addWidget(page)
        self.root_layout.addWidget(self._stack, 1)

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        sc = QScrollArea(self)
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setWidget(inner)
        return sc

    # ------------------------------------------------------------------
    # Tab 1: 音频
    # ------------------------------------------------------------------

    def _build_audio_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 2, 0)
        layout.setSpacing(8)

        self._lbl_filter_code = QLabel("F-5", self)
        self._lbl_filter_code.setProperty("role", "badgeAccent")
        self._card_filter = SectionCard("PCM 数字滤波器", right_widget=self._lbl_filter_code, parent=page)

        self._combo_filter = _StyledComboBox(accent_key=self.accent_key, parent=self._card_filter)
        self._combo_filter.currentIndexChanged.connect(self._on_filter_combo_changed)
        self._card_filter.body_layout.addWidget(self._combo_filter)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(4)
        self._filter_buttons: Dict[int, PillButton] = {}
        for flt in PCM_FILTERS:
            btn = PillButton(flt.code, checkable=True, parent=self._card_filter)
            btn.setMinimumHeight(24)
            btn.setStyleSheet("padding: 2px 2px; font-size: 11px;")
            btn.set_full_text(flt.code, f"{flt.full_label}\n{flt.description}")
            btn.clicked.connect(lambda _c=False, v=flt.value: self._on_filter_selected(v))
            quick_row.addWidget(btn)
            self._filter_buttons[flt.value] = btn
        self._card_filter.body_layout.addLayout(quick_row)

        desc_box = QFrame(self._card_filter)
        desc_box.setProperty("subcard", True)
        desc_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        desc_box.setMinimumHeight(60)
        dl = QVBoxLayout(desc_box)
        dl.setContentsMargins(9, 8, 9, 8)
        dl.setSpacing(4)
        self._lbl_filter_en = QLabel("", desc_box)
        self._lbl_filter_en.setFont(get_mono_font(9, bold=False))
        self._lbl_filter_en.setMinimumHeight(18)
        self._lbl_filter_en.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 11px;")
        dl.addWidget(self._lbl_filter_en)
        self._lbl_filter_desc = QLabel("", desc_box)
        self._lbl_filter_desc.setProperty("role", "muted")
        self._lbl_filter_desc.setWordWrap(True)
        self._lbl_filter_desc.setMinimumHeight(22)
        dl.addWidget(self._lbl_filter_desc)
        self._card_filter.body_layout.addWidget(desc_box)
        layout.addWidget(self._card_filter)

        # 声道平衡
        bal_card = SectionCard("声道平衡（L 19 ~ 0 ~ R 19）", parent=page)
        self._analog_balance_row = _BalanceControlRow("模拟平衡 (LO / HP)", accent_key=self.accent_key, parent=bal_card)
        self._analog_balance_row.balance_committed.connect(lambda v: self._call_ctrl("set_analog_balance", v))
        bal_card.body_layout.addWidget(self._analog_balance_row)
        self._bal_divider = _make_divider(bal_card)
        bal_card.body_layout.addWidget(self._bal_divider)
        self._opt_balance_row = _BalanceControlRow("光纤平衡 (OPT)", accent_key=self.accent_key, parent=bal_card)
        self._opt_balance_row.balance_committed.connect(lambda v: self._call_ctrl("set_opt_balance", v))
        bal_card.body_layout.addWidget(self._opt_balance_row)
        layout.addWidget(bal_card)

        # 光纤 / SPDIF 输入模式
        self._card_opt_mode = SectionCard("数字输入兼容模式 (OPT / SPDIF)", parent=page)
        self._seg_opt_mode = SegmentedControl(
            [(opt.value, opt.label) for opt in OPT_INPUT_MODE_OPTIONS],
            accent_key=self.accent_key,
            parent=self._card_opt_mode,
        )
        self._seg_opt_mode.selection_changed.connect(lambda v: self._on_opt_mode_selected(int(v)))
        self._card_opt_mode.body_layout.addWidget(self._seg_opt_mode)
        self._lbl_opt_mode_desc = QLabel(OPT_INPUT_MODE_OPTIONS[0].tooltip, self._card_opt_mode)
        self._lbl_opt_mode_desc.setProperty("role", "muted")
        self._lbl_opt_mode_desc.setWordWrap(True)
        self._card_opt_mode.body_layout.addWidget(self._lbl_opt_mode_desc)
        layout.addWidget(self._card_opt_mode)

        # Gen2 相位与音量步进卡片
        self._card_gen2_audio = SectionCard("相位与音量步进", parent=page)
        self._seg_polarity = SegmentedControl(
            [(opt.value, opt.label) for opt in POLARITY_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._card_gen2_audio,
        )
        self._seg_polarity.setFixedWidth(168)
        self._seg_polarity.selection_changed.connect(lambda v: self._call_ctrl("set_polarity", str(v)))
        self._row_polarity = SettingRow("输出绝对相位", self._seg_polarity, subtitle="标准或 180° 反相", parent=self._card_gen2_audio)
        self._card_gen2_audio.body_layout.addWidget(self._row_polarity)

        self._gen2_audio_div = _make_divider(self._card_gen2_audio)
        self._card_gen2_audio.body_layout.addWidget(self._gen2_audio_div)

        self._seg_vol_step = SegmentedControl(
            [(opt.value, opt.display_short) for opt in VOLUME_STEP_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._card_gen2_audio,
        )
        self._seg_vol_step.setFixedWidth(168)
        self._seg_vol_step.selection_changed.connect(lambda v: self._call_ctrl("set_volume_step", str(v)))
        self._row_vol_step = SettingRow("音量步进精度", self._seg_vol_step, subtitle="0.5 dB 精细 / 1.0 dB 快速", parent=self._card_gen2_audio)
        self._card_gen2_audio.body_layout.addWidget(self._row_vol_step)
        self._card_gen2_audio.hide()
        layout.addWidget(self._card_gen2_audio)

        layout.addStretch(1)
        self._update_filter_description(4)
        return self._wrap_scroll(page)

    # ------------------------------------------------------------------
    # Tab 2: 显示与电源
    # ------------------------------------------------------------------

    def _build_display_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 2, 0)
        layout.setSpacing(8)

        disp_card = SectionCard("机身屏幕显示", parent=page)
        self._seg_brightness = SegmentedControl(
            [(opt.value, opt.label) for opt in BRIGHTNESS_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=disp_card,
        )
        self._seg_brightness.setFixedWidth(188)
        self._seg_brightness.selection_changed.connect(lambda v: self._call_ctrl("set_brightness", int(v)))
        disp_card.body_layout.addWidget(SettingRow("屏幕亮度", self._seg_brightness, subtitle="调节机身屏幕亮度档位", parent=disp_card))

        self._div_disp_mode = _make_divider(disp_card)
        disp_card.body_layout.addWidget(self._div_disp_mode)
        self._seg_display_mode = SegmentedControl(
            [(opt.value, opt.display_short) for opt in DISPLAY_MODE_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=disp_card,
        )
        self._seg_display_mode.setFixedWidth(168)
        self._seg_display_mode.selection_changed.connect(lambda v: self._call_ctrl("set_display_mode", str(v)))
        self._row_disp_mode = SettingRow("常驻显示", self._seg_display_mode, subtitle="音量 (d-U) 或采样率 (d-S)", parent=disp_card)
        disp_card.body_layout.addWidget(self._row_disp_mode)

        self._div_home_page = _make_divider(disp_card)
        disp_card.body_layout.addWidget(self._div_home_page)
        self._seg_home_page = SegmentedControl(
            [(opt.value, opt.display_short) for opt in HOME_PAGE_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=disp_card,
        )
        self._seg_home_page.setFixedWidth(188)
        self._seg_home_page.selection_changed.connect(lambda v: self._call_ctrl("set_home_page", str(v)))
        self._row_home_page = SettingRow("彩屏主页样式", self._seg_home_page, subtitle="常规信息 / VU 表 / FFT 频谱", parent=disp_card)
        disp_card.body_layout.addWidget(self._row_home_page)

        self._div_screen_off = _make_divider(disp_card)
        disp_card.body_layout.addWidget(self._div_screen_off)
        self._screen_off_wrap = QWidget(disp_card)
        sol = QVBoxLayout(self._screen_off_wrap)
        sol.setContentsMargins(0, 0, 0, 0)
        sol.setSpacing(4)
        lbl_off = QLabel("自动息屏超时", self._screen_off_wrap)
        lbl_off.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px;")
        sol.addWidget(lbl_off)
        self._seg_screen_off = SegmentedControl(
            [(opt.value, opt.label) for opt in AUTO_SCREEN_OFF_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._screen_off_wrap,
        )
        self._seg_screen_off.selection_changed.connect(lambda v: self._call_ctrl("set_auto_screen_off", v))
        sol.addWidget(self._seg_screen_off)
        disp_card.body_layout.addWidget(self._screen_off_wrap)
        layout.addWidget(disp_card)

        # 自动待机（DX1 II / E50 II）
        self._lbl_standby_badge = QLabel("5 分钟", self)
        self._lbl_standby_badge.setProperty("role", "badge")
        self._card_auto_standby = SectionCard("电源与自动待机", right_widget=self._lbl_standby_badge, parent=page)
        self._seg_auto_standby = SegmentedControl(
            [(opt.value, opt.label) for opt in AUTO_STANDBY_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._card_auto_standby,
        )
        self._seg_auto_standby.selection_changed.connect(self._on_auto_standby_selected)
        self._card_auto_standby.body_layout.addWidget(self._seg_auto_standby)
        layout.addWidget(self._card_auto_standby)

        # 电源触发方式（DX5 II / DX9D / D900）
        self._card_power_trigger = SectionCard("开关机触发方式", parent=page)
        self._seg_power_trigger = SegmentedControl(
            [(opt.value, opt.label) for opt in POWER_TRIGGER_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._card_power_trigger,
        )
        self._seg_power_trigger.selection_changed.connect(lambda v: self._call_ctrl("set_power_trigger", str(v)))
        self._card_power_trigger.body_layout.addWidget(self._seg_power_trigger)
        self._card_power_trigger.hide()
        layout.addWidget(self._card_power_trigger)

        status_card = SectionCard("当前屏幕与运行状态", parent=page)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        self._lbl_disp_screen_state = self._add_kv_row(grid, 0, "机身屏幕", "亮屏中", mono=False)
        self._lbl_disp_ui_state = self._add_kv_row(grid, 1, "设备运行态", "正常运行", mono=False)
        status_card.body_layout.addLayout(grid)
        layout.addWidget(status_card)

        layout.addStretch(1)
        return self._wrap_scroll(page)

    # ------------------------------------------------------------------
    # Tab 3: 按键、遥控与无线连接
    # ------------------------------------------------------------------

    def _build_controls_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 2, 0)
        layout.setSpacing(8)

        # 旋钮卡片
        self._card_knob = SectionCard("前面板旋钮按键映射", parent=page)
        s_head = QHBoxLayout()
        lbl_s = QLabel("旋钮单击动作", self._card_knob)
        lbl_s.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px; font-weight: 500;")
        s_head.addWidget(lbl_s)
        self._lbl_knob_single_tag = QLabel("仅 USB 生效", self._card_knob)
        self._lbl_knob_single_tag.setProperty("role", "badge")
        self._lbl_knob_single_tag.hide()
        s_head.addWidget(self._lbl_knob_single_tag)
        s_head.addStretch(1)
        self._card_knob.body_layout.addLayout(s_head)

        s_row = QHBoxLayout()
        s_row.setSpacing(6)
        self._combo_knob_single = _StyledComboBox(accent_key=self.accent_key, parent=self._card_knob)
        self._combo_knob_single.setMaxVisibleItems(12)
        self._combo_knob_single.currentIndexChanged.connect(self._on_knob_single_changed)
        s_row.addWidget(self._combo_knob_single, 1)
        self._btn_test_single = QPushButton("测试触发", self._card_knob)
        self._btn_test_single.setProperty("role", "mini")
        self._btn_test_single.setFixedHeight(28)
        self._btn_test_single.setMinimumWidth(78)
        self._btn_test_single.clicked.connect(lambda: self._on_trigger_knob("single"))
        s_row.addWidget(self._btn_test_single)
        self._card_knob.body_layout.addLayout(s_row)

        self._lbl_knob_single_desc = QLabel("", self._card_knob)
        self._lbl_knob_single_desc.setProperty("role", "muted")
        self._lbl_knob_single_desc.setWordWrap(True)
        self._card_knob.body_layout.addWidget(self._lbl_knob_single_desc)

        self._knob_double_div = _make_divider(self._card_knob)
        self._card_knob.body_layout.addWidget(self._knob_double_div)

        self._knob_double_wrap = QWidget(self._card_knob)
        dwl = QVBoxLayout(self._knob_double_wrap)
        dwl.setContentsMargins(0, 0, 0, 0)
        dwl.setSpacing(5)
        d_head = QHBoxLayout()
        lbl_d = QLabel("旋钮双击动作", self._knob_double_wrap)
        lbl_d.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px; font-weight: 500;")
        d_head.addWidget(lbl_d)
        self._lbl_knob_double_tag = QLabel("仅 USB 生效", self._knob_double_wrap)
        self._lbl_knob_double_tag.setProperty("role", "badge")
        self._lbl_knob_double_tag.hide()
        d_head.addWidget(self._lbl_knob_double_tag)
        d_head.addStretch(1)
        dwl.addLayout(d_head)

        d_row = QHBoxLayout()
        d_row.setSpacing(6)
        self._combo_knob_double = _StyledComboBox(accent_key=self.accent_key, parent=self._knob_double_wrap)
        self._combo_knob_double.setMaxVisibleItems(12)
        self._combo_knob_double.currentIndexChanged.connect(self._on_knob_double_changed)
        d_row.addWidget(self._combo_knob_double, 1)
        self._btn_test_double = QPushButton("测试触发", self._knob_double_wrap)
        self._btn_test_double.setProperty("role", "mini")
        self._btn_test_double.setFixedHeight(28)
        self._btn_test_double.setMinimumWidth(78)
        self._btn_test_double.clicked.connect(lambda: self._on_trigger_knob("double"))
        d_row.addWidget(self._btn_test_double)
        dwl.addLayout(d_row)

        self._lbl_knob_double_desc = QLabel("", self._knob_double_wrap)
        self._lbl_knob_double_desc.setProperty("role", "muted")
        self._lbl_knob_double_desc.setWordWrap(True)
        dwl.addWidget(self._lbl_knob_double_desc)
        self._card_knob.body_layout.addWidget(self._knob_double_wrap)
        layout.addWidget(self._card_knob)

        # 红外遥控器卡片
        self._lbl_remote_badge = QLabel("已启用", self)
        self._lbl_remote_badge.setProperty("role", "badgeOk")
        remote_card = SectionCard("红外遥控器控制", right_widget=self._lbl_remote_badge, parent=page)

        self._sw_remote = ToggleSwitch(True, accent_key=self.accent_key, parent=remote_card)
        self._sw_remote.toggled.connect(self._on_remote_toggled)
        remote_card.body_layout.addWidget(SettingRow("遥控器总开关", self._sw_remote, subtitle="开启或关闭红外遥控接收", parent=remote_card))

        self._dx1_remote_extra = QWidget(remote_card)
        rel = QVBoxLayout(self._dx1_remote_extra)
        rel.setContentsMargins(0, 0, 0, 0)
        rel.setSpacing(6)
        rel.addWidget(_make_divider(self._dx1_remote_extra))
        self._seg_remote_arrow = SegmentedControl(
            [(opt.value, opt.label) for opt in REMOTE_ARROW_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._dx1_remote_extra,
        )
        self._seg_remote_arrow.setFixedWidth(182)
        self._seg_remote_arrow.selection_changed.connect(lambda v: self._call_ctrl("set_remote_arrow", str(v)))
        rel.addWidget(SettingRow("左右方向键", self._seg_remote_arrow, subtitle="上/下一曲仅 USB 生效", parent=self._dx1_remote_extra))
        rel.addWidget(_make_divider(self._dx1_remote_extra))
        lbl_rm = QLabel("静音键功能", self._dx1_remote_extra)
        lbl_rm.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px;")
        rel.addWidget(lbl_rm)
        self._seg_remote_mute = SegmentedControl(
            [(opt.value, opt.label) for opt in REMOTE_MUTE_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._dx1_remote_extra,
        )
        self._seg_remote_mute.selection_changed.connect(self._on_remote_mute_selected)
        rel.addWidget(self._seg_remote_mute)
        self._lbl_remote_mute_desc = QLabel(REMOTE_MUTE_OPTIONS[0].tooltip, self._dx1_remote_extra)
        self._lbl_remote_mute_desc.setProperty("role", "muted")
        self._lbl_remote_mute_desc.setWordWrap(True)
        rel.addWidget(self._lbl_remote_mute_desc)
        remote_card.body_layout.addWidget(self._dx1_remote_extra)
        layout.addWidget(remote_card)

        # Gen2 蓝牙与 USB UAC 卡片
        self._card_wireless = SectionCard("蓝牙与 USB 接口模式", parent=page)
        self._seg_bt_mode = SegmentedControl(
            [(opt.value, opt.display_short) for opt in BLUETOOTH_MODE_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._card_wireless,
        )
        self._seg_bt_mode.setFixedWidth(182)
        self._seg_bt_mode.selection_changed.connect(lambda v: self._call_ctrl("set_bluetooth_mode", str(v)))
        self._card_wireless.body_layout.addWidget(SettingRow("蓝牙电源模式", self._seg_bt_mode, subtitle="关闭 / 常开 / 仅蓝牙输入", parent=self._card_wireless))
        self._card_wireless.body_layout.addWidget(_make_divider(self._card_wireless))
        self._seg_uac = SegmentedControl(
            [(opt.value, opt.display_short) for opt in UAC_MODE_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._card_wireless,
        )
        self._seg_uac.setFixedWidth(168)
        self._seg_uac.selection_changed.connect(lambda v: self._call_ctrl("set_uac_mode", str(v)))
        self._card_wireless.body_layout.addWidget(SettingRow("USB 音频协议", self._seg_uac, subtitle="UAC 1.0 游戏机 / UAC 2.0 高清", parent=self._card_wireless))
        self._card_wireless.hide()
        layout.addWidget(self._card_wireless)

        layout.addStretch(1)
        return self._wrap_scroll(page)

    # ------------------------------------------------------------------
    # Tab 4: 循环范围
    # ------------------------------------------------------------------

    def _build_cycle_page(self) -> QWidget:
        wrapper = QWidget(self)
        outer = QVBoxLayout(wrapper)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        self._cycle_unsupported_card = SectionCard("当前机型说明", parent=wrapper)
        lbl_unsup = QLabel(
            "6 组硬件按键循环掩码 (0x810D) 为 DX1 II Next 固件专属功能；\n"
            "当前机型的常用输入/输出/滤波器与 Crossfeed 设置请直接在前 3 个分页中调节。",
            self._cycle_unsupported_card,
        )
        lbl_unsup.setProperty("role", "secondary")
        lbl_unsup.setWordWrap(True)
        self._cycle_unsupported_card.body_layout.addWidget(lbl_unsup)
        self._cycle_unsupported_card.hide()
        outer.addWidget(self._cycle_unsupported_card)

        self._cycle_content_host = QWidget(wrapper)
        ch_l = QVBoxLayout(self._cycle_content_host)
        ch_l.setContentsMargins(0, 0, 0, 0)
        ch_l.setSpacing(6)

        hint_bar = QFrame(self._cycle_content_host)
        hint_bar.setProperty("subcard", True)
        hb_l = QHBoxLayout(hint_bar)
        hb_l.setContentsMargins(9, 5, 9, 5)
        lbl_hint = QLabel("勾选按键循环切换时包含的候选项，每类范围至少保留 1 项。", hint_bar)
        lbl_hint.setProperty("role", "muted")
        hb_l.addWidget(lbl_hint)
        ch_l.addWidget(hint_bar)

        content = QWidget(self._cycle_content_host)
        grid_root = QVBoxLayout(content)
        grid_root.setContentsMargins(0, 0, 2, 2)
        grid_root.setSpacing(5)
        for spec in CYCLE_RANGE_GROUPS:
            grid_root.addWidget(self._build_cycle_group_card(spec, content))
        grid_root.addStretch(1)
        ch_l.addWidget(self._wrap_scroll(content), 1)
        outer.addWidget(self._cycle_content_host, 1)
        return wrapper

    def _build_cycle_group_card(self, spec: CycleGroupSpec, parent: QWidget) -> SectionCard:
        total = len(spec.items)
        count_lbl = QLabel(f"已选 {total}/{total}", parent)
        count_lbl.setProperty("role", "badge")
        self._cycle_count_labels[spec.key] = count_lbl
        card = SectionCard(spec.title, right_widget=count_lbl, margins=(10, 6, 10, 7), spacing=4, parent=parent)
        btn_entries: List[Tuple[int, PillButton]] = []
        if spec.key == "output" and len(spec.items) == 7:
            row1, row2 = QHBoxLayout(), QHBoxLayout()
            row1.setSpacing(4)
            row2.setSpacing(4)
            for idx, item in enumerate(spec.items):
                btn = PillButton(item.display_short, checkable=True, parent=card)
                btn.setMinimumHeight(23)
                btn.setStyleSheet("padding: 2px 3px; font-size: 11px;")
                btn.set_full_text(item.display_short, item.tooltip or item.label)
                btn.clicked.connect(lambda _c=False, g=spec, b=item.bit: self._on_cycle_bit_clicked(g, b))
                (row1 if idx < 4 else row2).addWidget(btn, 1)
                btn_entries.append((item.bit, btn))
            card.body_layout.addLayout(row1)
            card.body_layout.addLayout(row2)
        else:
            row = QHBoxLayout()
            row.setSpacing(4)
            for item in spec.items:
                btn = PillButton(item.display_short, checkable=True, parent=card)
                btn.setMinimumHeight(23)
                btn.setStyleSheet("padding: 2px 2px; font-size: 11px;")
                btn.set_full_text(item.display_short, item.tooltip or item.label)
                btn.clicked.connect(lambda _c=False, g=spec, b=item.bit: self._on_cycle_bit_clicked(g, b))
                row.addWidget(btn, 1)
                btn_entries.append((item.bit, btn))
            card.body_layout.addLayout(row)
        self._cycle_buttons[spec.key] = btn_entries
        return card

    # ------------------------------------------------------------------
    # Tab 5: 设备与系统
    # ------------------------------------------------------------------

    def _build_device_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 2, 0)
        layout.setSpacing(8)

        self._lbl_dev_proto = QLabel("离线", self)
        self._lbl_dev_proto.setProperty("role", "badge")
        conn_card = SectionCard("连接状态", right_widget=self._lbl_dev_proto, parent=page)

        status_row = QHBoxLayout()
        status_row.setSpacing(7)
        self._dev_status_dot = StatusDot(COLORS["text_muted"], size=9, parent=conn_card)
        status_row.addWidget(self._dev_status_dot)
        self._lbl_dev_conn = QLabel("未连接 Topping 设备", conn_card)
        self._lbl_dev_conn.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12.5px; font-weight: 600;")
        status_row.addWidget(self._lbl_dev_conn, 1)
        conn_card.body_layout.addLayout(status_row)

        self._lbl_dev_error = QLabel("", conn_card)
        self._lbl_dev_error.setStyleSheet(f"color: {COLORS['danger_text']}; font-size: 11px;")
        self._lbl_dev_error.setWordWrap(True)
        self._lbl_dev_error.hide()
        conn_card.body_layout.addWidget(self._lbl_dev_error)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self._btn_reconnect = QPushButton("重新连接", conn_card)
        self._btn_reconnect.setProperty("role", "ghost")
        self._btn_reconnect.setMinimumHeight(29)
        self._btn_reconnect.clicked.connect(self._on_reconnect_clicked)
        btn_row.addWidget(self._btn_reconnect, 1)
        self._btn_refresh = QPushButton("同步参数", conn_card)
        self._btn_refresh.setProperty("role", "ghost")
        self._btn_refresh.setMinimumHeight(29)
        self._btn_refresh.clicked.connect(self._on_refresh_clicked)
        btn_row.addWidget(self._btn_refresh, 1)
        conn_card.body_layout.addLayout(btn_row)
        layout.addWidget(conn_card)

        # 硬件与固件信息
        info_card = SectionCard(f"设备与软件信息 · v{__version__}", parent=page)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        self._lbl_info_model = self._add_kv_row(grid, 0, "设备型号", DEVICE_MODEL_NAME, mono=False)

        sn_wrap = QWidget(info_card)
        sn_l = QHBoxLayout(sn_wrap)
        sn_l.setContentsMargins(0, 0, 0, 0)
        sn_l.setSpacing(5)
        self._lbl_info_sn = QLabel("--", sn_wrap)
        self._lbl_info_sn.setProperty("role", "mono")
        self._lbl_info_sn.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sn_l.addWidget(self._lbl_info_sn, 1)
        self._btn_copy_sn = QPushButton("复制", sn_wrap)
        self._btn_copy_sn.setProperty("role", "mini")
        self._btn_copy_sn.setFixedHeight(20)
        self._btn_copy_sn.clicked.connect(self._on_copy_sn_clicked)
        self._btn_copy_sn.hide()
        sn_l.addWidget(self._btn_copy_sn)
        sn_key = QLabel("序列号", info_card)
        sn_key.setProperty("role", "muted")
        grid.addWidget(sn_key, 1, 0)
        grid.addWidget(sn_wrap, 1, 1)

        self._lbl_info_hw = self._add_kv_row(grid, 2, "硬件版本", "--")
        self._lbl_info_sw = self._add_kv_row(grid, 3, "主固件版本", "--")
        self._lbl_info_uac2 = self._add_kv_row(grid, 4, "UAC2 固件", "--")
        self._lbl_info_uac1 = self._add_kv_row(grid, 5, "UAC1 固件", "--")
        self._lbl_info_proto = self._add_kv_row(grid, 6, "协议模式", "--", mono=False)
        self._lbl_info_stream = self._add_kv_row(grid, 7, "当前音频流", "--")
        grid.setColumnStretch(1, 1)
        info_card.body_layout.addLayout(grid)
        layout.addWidget(info_card)

        # 多机型离线模拟切换卡
        demo_card = SectionCard("多机型协议模拟预览", parent=page)
        demo_hint = QLabel("未持有对应实体设备时，可切换模拟设备完整测试界面与 16 字节 HID 协议帧。", demo_card)
        demo_hint.setProperty("role", "muted")
        demo_hint.setWordWrap(True)
        demo_card.body_layout.addWidget(demo_hint)

        demo_grid = QGridLayout()
        demo_grid.setSpacing(4)
        for idx, fam in enumerate(SUPPORTED_FAMILIES):
            prof = DEVICE_PROFILES[fam]
            btn = QPushButton(prof.short_name, demo_card)
            btn.setProperty("role", "mini")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumHeight(24)
            btn.clicked.connect(lambda _c=False, f=fam: self.demo_requested.emit(f))
            demo_grid.addWidget(btn, idx // 3, idx % 3)
        btn_real = QPushButton("切回真机", demo_card)
        btn_real.setProperty("role", "mini")
        btn_real.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_real.setMinimumHeight(24)
        btn_real.clicked.connect(lambda: self.demo_requested.emit(""))
        demo_grid.addWidget(btn_real, len(SUPPORTED_FAMILIES) // 3, len(SUPPORTED_FAMILIES) % 3)
        demo_card.body_layout.addLayout(demo_grid)
        layout.addWidget(demo_card)

        # 危险区：恢复出厂
        danger_card = QFrame(page)
        danger_card.setObjectName("DangerZoneCard")
        danger_card.setStyleSheet(
            f"QFrame#DangerZoneCard {{ background-color: {COLORS['danger_soft']};"
            f" border: 1px solid {COLORS['danger_border']}; border-radius: 10px; }}"
        )
        dl = QVBoxLayout(danger_card)
        dl.setContentsMargins(11, 9, 11, 10)
        dl.setSpacing(6)
        d_head = QHBoxLayout()
        d_head.setSpacing(6)
        lbl_di = QLabel(danger_card)
        lbl_di.setPixmap(_make_warning_icon(COLORS["danger"], 14).pixmap(14, 14))
        d_head.addWidget(lbl_di)
        d_title = QLabel("危险操作", danger_card)
        d_title.setStyleSheet(f"color: {COLORS['danger_text']}; font-size: 11px; font-weight: 700;")
        d_head.addWidget(d_title)
        d_head.addStretch(1)
        dl.addLayout(d_head)
        self._btn_factory_reset = QPushButton("恢复出厂设置…", danger_card)
        self._btn_factory_reset.setProperty("role", "danger")
        self._btn_factory_reset.setMinimumHeight(30)
        self._btn_factory_reset.clicked.connect(self._on_factory_reset_clicked)
        dl.addWidget(self._btn_factory_reset)
        layout.addWidget(danger_card)

        layout.addStretch(1)
        return self._wrap_scroll(page)

    @staticmethod
    def _add_kv_row(grid: QGridLayout, row: int, label_text: str, value_text: str, *, mono: bool = True) -> QLabel:
        k = QLabel(label_text)
        k.setProperty("role", "muted")
        v = QLabel(value_text)
        v.setProperty("role", "mono" if mono else "secondary")
        if not mono:
            v.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px; font-weight: 500;")
        v.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(k, row, 0)
        grid.addWidget(v, row, 1)
        return v

    # ------------------------------------------------------------------
    # 按机型动态适配 Extra 面板
    # ------------------------------------------------------------------

    def _apply_device_profile(self, family: str) -> None:
        if family == self._active_family:
            return
        self._active_family = family
        prof = get_device_profile(family)

        # Tab 1: 音频
        self._card_filter.setVisible(prof.pcm_filter_count > 0)
        if prof.pcm_filter_count > 0:
            self._combo_filter.blockSignals(True)
            self._combo_filter.clear()
            for flt in PCM_FILTERS[: prof.pcm_filter_count]:
                self._combo_filter.addItem(flt.label, flt.value)
            self._combo_filter.blockSignals(False)
            for fv, btn in self._filter_buttons.items():
                btn.setVisible(fv < prof.pcm_filter_count)

        self._analog_balance_row.set_title("模拟平衡 (LO / HP)" if family == "dx1ii" else "左右声道平衡")
        self._bal_divider.setVisible(prof.supports_opt_balance)
        self._opt_balance_row.setVisible(prof.supports_opt_balance)
        self._card_opt_mode.setVisible(prof.supports_opt_input_mode)

        show_gen2_audio = prof.supports_polarity or prof.supports_volume_step
        self._card_gen2_audio.setVisible(show_gen2_audio)
        self._row_polarity.setVisible(prof.supports_polarity)
        self._gen2_audio_div.setVisible(prof.supports_polarity and prof.supports_volume_step)
        self._row_vol_step.setVisible(prof.supports_volume_step)

        # Tab 2: 显示电源
        self._seg_brightness.set_options([(o.value, o.label) for o in prof.brightness_options])
        self._div_disp_mode.setVisible(prof.supports_resident_display)
        self._row_disp_mode.setVisible(prof.supports_resident_display)
        self._div_home_page.setVisible(prof.supports_home_page)
        self._row_home_page.setVisible(prof.supports_home_page)
        has_screen_off = len(prof.auto_screen_off_options) > 0
        self._div_screen_off.setVisible(has_screen_off)
        self._screen_off_wrap.setVisible(has_screen_off)
        if has_screen_off:
            self._seg_screen_off.set_options([(o.value, o.label) for o in prof.auto_screen_off_options])
        self._card_auto_standby.setVisible(len(prof.auto_standby_options) > 0)
        self._card_power_trigger.setVisible(prof.supports_power_trigger)

        # Tab 3: 按键遥控与无线
        has_knob = len(prof.knob_options) > 0
        self._card_knob.setVisible(has_knob)
        if has_knob:
            for combo in (self._combo_knob_single, self._combo_knob_double):
                combo.blockSignals(True)
                combo.clear()
                for opt in prof.knob_options:
                    combo.addItem(opt.label, opt.value)
                combo.blockSignals(False)
            self._btn_test_single.setVisible(prof.supports_knob_test)
            self._btn_test_double.setVisible(prof.supports_knob_test)
            self._knob_double_div.setVisible(prof.supports_knob_double)
            self._knob_double_wrap.setVisible(prof.supports_knob_double)

        self._dx1_remote_extra.setVisible(prof.supports_remote_arrow or prof.supports_remote_mute)
        self._card_wireless.setVisible(prof.supports_bluetooth_mode or prof.supports_uac_mode)

        # Tab 4: 循环范围
        self._cycle_content_host.setVisible(prof.supports_cycle_ranges)
        self._cycle_unsupported_card.setVisible(not prof.supports_cycle_ranges)

    # ------------------------------------------------------------------
    # 公共接口与位置跟随（macOS 顶对齐 / Windows 底对齐）
    # ------------------------------------------------------------------

    def select_tab(self, tab_key: str) -> None:
        idx = self._tab_index_map.get(tab_key)
        if idx is None:
            return
        self._tab_bar.set_value(tab_key, emit=False)
        self._stack.setCurrentIndex(idx)

    def apply_accent(self, accent_key: str) -> None:
        super().apply_accent(accent_key)
        if not hasattr(self, "_lbl_header_icon"):
            return
        acc = get_accent(self.accent_key)
        self._lbl_header_icon.setPixmap(make_vector_icon("settings", acc.primary, 15).pixmap(15, 15))
        self._btn_close.setIcon(make_vector_icon("close", COLORS["text_secondary"], 13))
        self._btn_close.setIconSize(QSize(13, 13))
        play_icon = _make_play_icon(acc.primary, 11)
        self._btn_test_single.setIcon(play_icon)
        self._btn_test_double.setIcon(play_icon)
        self._btn_reconnect.setIcon(make_vector_icon("refresh", COLORS["text_primary"], 13))
        refresh_widget_style(self._lbl_extra_badge)
        refresh_widget_style(self._lbl_filter_code)
        refresh_widget_style(self._lbl_dev_proto)

    def toggle_attached(self, anchor_rect: QRect) -> bool:
        self._anchor_rect = QRect(anchor_rect)
        if self.isVisible():
            self._fade_anim.stop()
            self.hide()
            return False
        self.reposition_to_anchor(anchor_rect)
        self._fade_anim.stop()
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()
        return True

    def reposition_to_anchor(self, anchor_rect: QRect) -> None:
        self._anchor_rect = QRect(anchor_rect)
        screen = QGuiApplication.screenAt(anchor_rect.center()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)

        target_h = min(max(self.PANEL_HEIGHT, anchor_rect.height()), max(520, avail.height() - 28))
        self.resize(self.PANEL_WIDTH, target_h)
        w, h = self.width(), self.height()

        left_x = anchor_rect.left() - w - self.ATTACH_GAP
        right_x = anchor_rect.right() + 1 + self.ATTACH_GAP
        if left_x >= avail.left() + 6:
            x = left_x
        elif right_x + w <= avail.right() - 6:
            x = right_x
        else:
            x = max(avail.left() + 6, min(left_x, avail.right() - w - 6))

        if sys.platform == "darwin":
            y = anchor_rect.top()
        else:
            y = anchor_rect.bottom() - h + 1
        y = max(avail.top() + 8, min(y, avail.bottom() - h - 6))
        self.move(QPoint(x, y))

    # ------------------------------------------------------------------
    # 状态刷新
    # ------------------------------------------------------------------

    def update_state(self, state: Any) -> None:
        self._state = state
        self._syncing_ui = True
        try:
            connected = bool(getattr(state, "connected", False))
            family = str(getattr(state, "device_family", "dx1ii") or "dx1ii")
            if connected:
                self._apply_device_profile(family)
            prof = get_device_profile(family)

            standby = bool(getattr(state, "standby", False))
            sync_status = str(getattr(state, "sync_status", "disconnected") or "disconnected")
            protocol_mode = str(getattr(state, "protocol_mode", "next") or "next")
            ui_state = str(getattr(state, "device_ui_state", "working") or "working")
            is_busy = bool(getattr(state, "is_device_busy", False))
            is_next = (family == "dx1ii" and protocol_mode == "next")
            active = connected and not standby and not is_busy
            next_active = active and (is_next if family == "dx1ii" else True)

            if not connected:
                self._lbl_proto_badge.setText("未连接")
                self._lbl_proto_badge.setProperty("role", "badge")
                self._set_banner("设备未连接，可在「设备系统」页开启多机型模拟预览。", COLORS["text_muted"], pulsing=True)
            elif is_busy:
                state_zh = DEVICE_UI_STATE_LABELS.get(ui_state, ui_state)
                self._lbl_proto_badge.setText(state_zh)
                self._lbl_proto_badge.setProperty("role", "badge")
                self._set_banner(f"设备当前处于「{state_zh}」，参数暂时锁定。", COLORS["warning"], pulsing=True)
            elif standby:
                self._lbl_proto_badge.setText("待机中")
                self._lbl_proto_badge.setProperty("role", "badge")
                self._set_banner(TOOLTIPS["standby_locked"], COLORS["warning"], pulsing=False)
            elif family == "dx1ii" and not is_next:
                self._lbl_proto_badge.setText("Legacy")
                self._lbl_proto_badge.setProperty("role", "badge")
                self._set_banner(TOOLTIPS["legacy_limited"], COLORS["warning"], pulsing=False)
            else:
                self._lbl_proto_badge.setText(prof.short_name)
                self._lbl_proto_badge.setProperty("role", "badgeOk")
                self._status_banner.hide()
            refresh_widget_style(self._lbl_proto_badge)

            # Audio
            if prof.pcm_filter_count > 0:
                pcm_filter = max(0, min(prof.pcm_filter_count - 1, int(getattr(state, "pcm_filter", 0) or 0)))
                self._combo_filter.setEnabled(active)
                c_idx = self._combo_filter.findData(pcm_filter)
                if c_idx >= 0 and self._combo_filter.currentIndex() != c_idx:
                    self._combo_filter.setCurrentIndex(c_idx)
                for fv, btn in self._filter_buttons.items():
                    btn.setEnabled(active)
                    btn.set_checked_silently(fv == pcm_filter)
                self._update_filter_description(pcm_filter)

            self._analog_balance_row.set_interactive(active)
            self._analog_balance_row.set_balance_silently(int(getattr(state, "analog_balance", 0) or 0))
            if prof.supports_opt_balance:
                self._opt_balance_row.set_interactive(next_active)
                self._opt_balance_row.set_balance_silently(int(getattr(state, "opt_balance", 0) or 0))
            if prof.supports_opt_input_mode:
                opt_mode = 1 if int(getattr(state, "opt_input_mode", 0) or 0) == 1 else 0
                self._seg_opt_mode.setEnabled(active)
                self._seg_opt_mode.set_value(opt_mode, emit=False)
                self._lbl_opt_mode_desc.setText(OPT_INPUT_MODE_OPTIONS[opt_mode].tooltip)
            if prof.supports_polarity:
                self._seg_polarity.setEnabled(active)
                self._seg_polarity.set_value(str(getattr(state, "polarity", "normal")), emit=False)
            if prof.supports_volume_step:
                self._seg_vol_step.setEnabled(active)
                self._seg_vol_step.set_value(str(getattr(state, "volume_step", "half_db")), emit=False)

            # Display & Power
            self._seg_brightness.setEnabled(active)
            self._seg_brightness.set_value(int(getattr(state, "brightness", 2) or 2), emit=False)
            if prof.supports_resident_display:
                self._seg_display_mode.setEnabled(active)
                self._seg_display_mode.set_value(str(getattr(state, "display_mode", "volume")), emit=False)
            if prof.supports_home_page:
                self._seg_home_page.setEnabled(active)
                self._seg_home_page.set_value(str(getattr(state, "home_page", "normal")), emit=False)
            if prof.auto_screen_off_options:
                self._seg_screen_off.setEnabled(next_active)
                self._seg_screen_off.set_value(getattr(state, "auto_screen_off", "off"), emit=False)
            if prof.auto_standby_options:
                auto_stby = getattr(state, "auto_standby", 5)
                self._seg_auto_standby.setEnabled(active)
                self._seg_auto_standby.set_value(auto_stby, emit=False)
                self._lbl_standby_badge.setText(AUTO_STANDBY_LABELS.get(auto_stby, str(auto_stby)))
            if prof.supports_power_trigger:
                self._seg_power_trigger.setEnabled(active)
                self._seg_power_trigger.set_value(str(getattr(state, "power_trigger", "signal")), emit=False)

            screen_awake = bool(getattr(state, "screen_awake", True))
            if not connected:
                self._lbl_disp_screen_state.setText("未连接")
                self._lbl_disp_ui_state.setText("--")
            else:
                self._lbl_disp_screen_state.setText("待机熄屏" if standby else ("亮屏中" if screen_awake else "自动息屏中"))
                self._lbl_disp_ui_state.setText(DEVICE_UI_STATE_LABELS.get(ui_state, ui_state))

            # Controls & Wireless
            if prof.knob_options:
                ks = str(getattr(state, "knob_single_action", prof.knob_options[0].value))
                kd = str(getattr(state, "knob_double_action", prof.knob_options[0].value))
                self._set_combo_by_data(self._combo_knob_single, ks)
                self._set_combo_by_data(self._combo_knob_double, kd)
                self._combo_knob_single.setEnabled(active)
                self._combo_knob_double.setEnabled(active)
                caps = int(getattr(state, "knob_event_capabilities", 3) or 0)
                self._btn_test_single.setEnabled(active and bool(caps & 1))
                self._btn_test_double.setEnabled(active and bool(caps & 2))
                self._refresh_knob_descriptions()

            remote_en = bool(getattr(state, "remote_enabled", True))
            self._sw_remote.setEnabled(active)
            self._sw_remote.set_checked_silently(remote_en)
            self._lbl_remote_badge.setText("已启用" if remote_en else "已禁用")
            self._lbl_remote_badge.setProperty("role", "badgeOk" if remote_en else "badge")
            refresh_widget_style(self._lbl_remote_badge)

            if prof.supports_remote_arrow:
                self._seg_remote_arrow.setEnabled(next_active)
                self._seg_remote_arrow.set_value(str(getattr(state, "remote_arrow_action", "input")), emit=False)
            if prof.supports_remote_mute:
                rm = str(getattr(state, "remote_mute_action", "mute"))
                self._seg_remote_mute.setEnabled(next_active)
                self._seg_remote_mute.set_value(rm, emit=False)
                self._update_remote_mute_desc(rm)
            if prof.supports_bluetooth_mode:
                self._seg_bt_mode.setEnabled(active)
                self._seg_bt_mode.set_value(str(getattr(state, "bluetooth_mode", "always")), emit=False)
            if prof.supports_uac_mode:
                self._seg_uac.setEnabled(active)
                self._seg_uac.set_value(str(getattr(state, "uac_mode", "uac2")), emit=False)

            # Cycle (DX1 II)
            if prof.supports_cycle_ranges:
                peq_names = tuple(getattr(state, "peq_names", ("EQ1", "EQ2", "EQ3")) or ())
                for spec in CYCLE_RANGE_GROUPS:
                    mask = int(getattr(state, spec.state_field, spec.full_mask) or 0) & spec.full_mask
                    self._cycle_count_labels[spec.key].setText(f"已选 {count_mask_bits(mask, spec.full_mask)}/{len(spec.items)}")
                    for idx, (bit, btn) in enumerate(self._cycle_buttons[spec.key]):
                        btn.setEnabled(next_active)
                        btn.set_checked_silently(bool(mask & bit))
                        if spec.key == "eq" and idx >= 1 and (idx - 1) < len(peq_names):
                            rn = str(peq_names[idx - 1]).strip()
                            if rn:
                                btn.set_full_text(f"EQ{idx}", f"EQ{idx}：{rn}")

            # Device page
            self._update_device_page(state, connected, standby, sync_status, protocol_mode, is_next)
        finally:
            self._syncing_ui = False

    def _update_device_page(self, state: Any, connected: bool, standby: bool, sync_status: str, protocol_mode: str, is_next: bool) -> None:
        is_sim = bool(getattr(state, "is_simulated", False))
        if not connected:
            self._dev_status_dot.set_color(COLORS["text_muted"])
            self._dev_status_dot.set_pulsing(True)
            self._lbl_dev_conn.setText("未连接 Topping 设备")
            self._lbl_dev_proto.setText("离线")
            self._lbl_dev_proto.setProperty("role", "badge")
        elif sync_status == "syncing":
            self._dev_status_dot.set_color(COLORS["warning"])
            self._dev_status_dot.set_pulsing(True)
            self._lbl_dev_conn.setText("已连接 · 正在同步参数…")
            self._lbl_dev_proto.setText("同步中")
            self._lbl_dev_proto.setProperty("role", "badge")
        elif standby:
            self._dev_status_dot.set_color(COLORS["warning"])
            self._dev_status_dot.set_pulsing(False)
            self._lbl_dev_conn.setText("已连接 · 设备待机中")
            self._lbl_dev_proto.setText("模拟" if is_sim else "待机")
            self._lbl_dev_proto.setProperty("role", "badgeWarn" if is_sim else "badgeAccent")
        else:
            self._dev_status_dot.set_color(COLORS["success"])
            self._dev_status_dot.set_pulsing(False)
            suffix = "模拟协议就绪" if is_sim else ("参数同步完成" if sync_status == "ready" else "部分参数未就绪")
            self._lbl_dev_conn.setText(f"已连接 · {suffix}")
            self._lbl_dev_proto.setText("模拟模式" if is_sim else PROTOCOL_MODE_LABELS.get(protocol_mode, protocol_mode).split(" ")[0])
            self._lbl_dev_proto.setProperty("role", "badgeWarn" if is_sim else "badgeOk")
        refresh_widget_style(self._lbl_dev_proto)

        err = str(getattr(state, "last_error", "") or "").strip()
        self._lbl_dev_error.setText(f"最近错误：{err}" if err else "")
        self._lbl_dev_error.setVisible(bool(err))
        self._btn_refresh.setEnabled(connected)
        self._btn_factory_reset.setEnabled(connected and not bool(getattr(state, "is_device_busy", False)))

        model = str(getattr(state, "model_name", "") or "").strip()
        self._lbl_info_model.setText(f"TOPPING {model}" if (model and "TOPPING" not in model.upper()) else (model or DEVICE_MODEL_NAME))
        sn = str(getattr(state, "serial_number", "") or "").strip()
        if connected and sn:
            fm = QFontMetrics(self._lbl_info_sn.font())
            self._lbl_info_sn.setText(fm.elidedText(sn, Qt.TextElideMode.ElideMiddle, 200))
            self._lbl_info_sn.setToolTip(sn)
            self._btn_copy_sn.show()
        else:
            self._lbl_info_sn.setText("--")
            self._btn_copy_sn.hide()

        self._lbl_info_hw.setText(self._fmt_ver(getattr(state, "hardware_version", None), connected))
        self._lbl_info_sw.setText(self._fmt_ver(getattr(state, "software_version", None), connected))
        self._lbl_info_uac2.setText(self._fmt_ver(getattr(state, "uac2_version", None), connected, prefix=""))
        self._lbl_info_uac1.setText(self._fmt_ver(getattr(state, "uac1_version", None), connected, prefix=""))
        flag = getattr(state, "web_feature_flag", None)
        proto_text = PROTOCOL_MODE_LABELS.get(protocol_mode, protocol_mode)
        if connected and flag is not None:
            proto_text = f"{proto_text} (0x{int(flag):02X})"
        self._lbl_info_proto.setText(proto_text if connected else "--")
        sr_text = str(getattr(state, "sample_rate_text", "") or "").strip()
        self._lbl_info_stream.setText((sr_text or "未锁定") if connected else "--")

    @staticmethod
    def _fmt_ver(val: Any, connected: bool, *, prefix: str = "v") -> str:
        if not connected or not val:
            return "--"
        s = str(val).strip()
        if not s:
            return "--"
        return f"{prefix}{s}" if (prefix and not s.lower().startswith(prefix.lower())) else s

    # ------------------------------------------------------------------
    # 交互回调
    # ------------------------------------------------------------------

    def _call_ctrl(self, method: str, *args: Any) -> Any:
        if self._controller is None:
            return None
        fn: Optional[Callable[..., Any]] = getattr(self._controller, method, None)
        if callable(fn):
            try:
                return fn(*args)
            except Exception as exc:
                self.show_toast(f"操作失败：{exc}", level="error")
        return None

    def _set_banner(self, text: str, dot_color: str, *, pulsing: bool) -> None:
        self._banner_dot.set_color(dot_color)
        self._banner_dot.set_pulsing(pulsing)
        self._lbl_banner.setText(text)
        self._status_banner.show()

    def _on_filter_combo_changed(self, _index: int) -> None:
        if self._syncing_ui:
            return
        val = self._combo_filter.currentData()
        if val is not None:
            self._on_filter_selected(int(val))

    def _on_filter_selected(self, value: int) -> None:
        if self._syncing_ui:
            return
        clamped = max(0, min(7, int(value)))
        self._syncing_ui = True
        try:
            idx = self._combo_filter.findData(clamped)
            if idx >= 0:
                self._combo_filter.setCurrentIndex(idx)
            for fv, btn in self._filter_buttons.items():
                btn.set_checked_silently(fv == clamped)
            self._update_filter_description(clamped)
        finally:
            self._syncing_ui = False
        self._call_ctrl("set_pcm_filter", clamped)

    def _update_filter_description(self, index: int) -> None:
        flt = get_pcm_filter(index)
        self._lbl_filter_code.setText(flt.code)
        self._lbl_filter_en.setText(f"{flt.code}  {flt.name_en}")
        self._lbl_filter_desc.setText(flt.description)

    def _on_opt_mode_selected(self, mode: int) -> None:
        m = 1 if mode == 1 else 0
        self._lbl_opt_mode_desc.setText(OPT_INPUT_MODE_OPTIONS[m].tooltip)
        self._call_ctrl("set_opt_input_mode", m)

    def _on_auto_standby_selected(self, value: Any) -> None:
        self._lbl_standby_badge.setText(AUTO_STANDBY_LABELS.get(value, str(value)))
        self._call_ctrl("set_auto_standby", value)

    def _on_knob_single_changed(self, _index: int) -> None:
        if self._syncing_ui:
            return
        action = self._combo_knob_single.currentData()
        if action:
            self._refresh_knob_descriptions()
            self._call_ctrl("set_knob_single", str(action))

    def _on_knob_double_changed(self, _index: int) -> None:
        if self._syncing_ui:
            return
        action = self._combo_knob_double.currentData()
        if action:
            self._refresh_knob_descriptions()
            self._call_ctrl("set_knob_double", str(action))

    def _refresh_knob_descriptions(self) -> None:
        sv = str(self._combo_knob_single.currentData() or "")
        dv = str(self._combo_knob_double.currentData() or "")
        self._lbl_knob_single_tag.setVisible(sv in _USB_ONLY_KNOB_ACTIONS)
        self._lbl_knob_double_tag.setVisible(dv in _USB_ONLY_KNOB_ACTIONS)
        self._lbl_knob_single_desc.setText(KNOB_ACTION_TOOLTIPS.get(sv, ""))
        self._lbl_knob_double_desc.setText(KNOB_ACTION_TOOLTIPS.get(dv, ""))

    def _on_trigger_knob(self, kind: str) -> None:
        ok = self._call_ctrl("trigger_knob_event", kind)
        label = "旋钮单击" if kind == "single" else "旋钮双击"
        self.show_toast(
            f"无法触发{label}，请检查连接" if ok is False else f"已发送{label}测试事件",
            level="warning" if ok is False else "info",
            duration_ms=1500,
        )

    def _on_remote_toggled(self, checked: bool) -> None:
        if self._syncing_ui:
            return
        self._lbl_remote_badge.setText("已启用" if checked else "已禁用")
        self._lbl_remote_badge.setProperty("role", "badgeOk" if checked else "badge")
        refresh_widget_style(self._lbl_remote_badge)
        self._call_ctrl("set_remote_enabled", checked)

    def _on_remote_mute_selected(self, value: Any) -> None:
        action = str(value)
        self._update_remote_mute_desc(action)
        self._call_ctrl("set_remote_mute", action)

    def _update_remote_mute_desc(self, action: str) -> None:
        for opt in REMOTE_MUTE_OPTIONS:
            if opt.value == action:
                self._lbl_remote_mute_desc.setText(opt.tooltip)
                return

    def _on_cycle_bit_clicked(self, spec: CycleGroupSpec, bit: int) -> None:
        if self._syncing_ui:
            return
        cur_mask = int(getattr(self._state, spec.state_field, spec.full_mask) or 0) if self._state else spec.full_mask
        if not can_toggle_cycle_bit(cur_mask, bit, spec.full_mask):
            for b, btn in self._cycle_buttons[spec.key]:
                if b == bit:
                    btn.set_checked_silently(True)
                    break
            self.show_toast(f"「{spec.title}」至少需保留 1 项", level="warning", duration_ms=2000)
            return
        self._call_ctrl("toggle_cycle_bit", spec.key, bit)

    def _on_reconnect_clicked(self) -> None:
        self.show_toast("正在重新连接 Topping 设备…", level="info", duration_ms=1600)
        self._call_ctrl("reconnect")

    def _on_refresh_clicked(self) -> None:
        self._call_ctrl("refresh_state")
        self.show_toast("已请求重新同步设备参数", level="info", duration_ms=1400)

    def _on_copy_sn_clicked(self) -> None:
        sn = str(getattr(self._state, "serial_number", "") or "").strip() if self._state else ""
        if sn and QGuiApplication.clipboard() is not None:
            QGuiApplication.clipboard().setText(sn)
            self.show_toast("序列号已复制到剪贴板", level="success", duration_ms=1500)

    def _on_factory_reset_clicked(self) -> None:
        prof = get_device_profile(self._active_family)
        self._modal_open = True
        try:
            confirmed, include_peq = FactoryResetDialog.ask(
                show_peq_option=prof.supports_peq_factory_reset,
                accent_key=self.accent_key,
                parent=self,
            )
        finally:
            self._modal_open = False
        if not confirmed:
            return
        ok = self._call_ctrl("factory_reset", include_peq)
        self.show_toast("恢复出厂指令发送失败" if ok is False else "已发送恢复出厂设置指令…", level="error" if ok is False else "info")

    @staticmethod
    def _set_combo_by_data(combo: QComboBox, value: Any) -> None:
        idx = combo.findData(value)
        if idx >= 0 and combo.currentIndex() != idx:
            combo.setCurrentIndex(idx)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event) -> None:  # type: ignore[override]
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and not self._modal_open:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)
