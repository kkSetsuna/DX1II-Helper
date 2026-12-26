"""G-Helper 风格 Topping DX1 II 紧凑暗黑主悬浮控制面板。"""

from __future__ import annotations

import time
from typing import Any, Optional, Sequence

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QColor, QCursor, QGuiApplication, QHideEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .constants import (
    DEVICE_MODEL_NAME,
    DEVICE_UI_STATE_LABELS,
    DIALOG_TEXTS,
    GAIN_OPTIONS,
    INPUT_OPTIONS,
    OUTPUT_BIT_HP,
    OUTPUT_BIT_LO,
    OUTPUT_BIT_OPT,
    PEQ_ROUTE_OPTIONS,
    SCENE_SLOT_OPTIONS,
)
from .theme import (
    COLORS,
    DEFAULT_ACCENT,
    apply_win11_rounded_corners,
    build_stylesheet,
    get_accent,
)
from .widgets import (
    AccentCheckBox,
    AccentPicker,
    AccentSlider,
    ConfirmDialog,
    FramelessCardWindow,
    MiniVuMeter,
    PillButton,
    SectionCard,
    SegmentedControl,
    StatusDot,
    ToggleSwitch,
    make_vector_icon,
    refresh_widget_style,
)


# DX1 II 合法原始音量表（共 109 档：0..890 步长 10，895..990 步长 5）
VOLUME_RAW_STEPS: tuple[int, ...] = tuple(range(0, 891, 10)) + tuple(range(895, 991, 5))


def volume_raw_to_slider_index(raw: int) -> int:
    """将硬件原始音量 (0..990) 映射为 0..108 离散滑块刻度。"""
    clamped = max(0, min(990, int(raw)))
    if clamped <= 890:
        return round(clamped / 10)
    return 89 + round((clamped - 890) / 5)


def slider_index_to_volume_raw(index: int) -> int:
    """将 0..108 滑块刻度映射回硬件合法原始音量 (0..990)。"""
    idx = max(0, min(len(VOLUME_RAW_STEPS) - 1, int(index)))
    return VOLUME_RAW_STEPS[idx]


def format_volume_raw(raw: int) -> str:
    """将 0..990 原始音量格式化为等宽 dB 字符串（如 -5.0 dB）。"""
    idx = volume_raw_to_slider_index(raw)
    snapped = VOLUME_RAW_STEPS[idx]
    db = -99.0 + snapped / 10.0
    if abs(db) < 0.05:
        db = 0.0
    return f"{db:.1f} dB"


class StandbyOverlay(QWidget):
    """设备待机时覆盖控制区的优雅暗黑磨砂唤醒遮罩。"""

    wake_requested = Signal()

    def __init__(self, accent_key: str = DEFAULT_ACCENT, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._accent_key = accent_key
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._icon_label = QLabel(self)
        self._icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_label.setFixedSize(48, 48)
        layout.addWidget(self._icon_label, 0, Qt.AlignmentFlag.AlignCenter)

        title = QLabel("设备已进入待机模式", self)
        title.setProperty("role", "title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        sub = QLabel("硬件输出已静音保护，点击下方按钮立即唤醒", self)
        sub.setProperty("role", "muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(sub)

        self._wake_btn = QPushButton("点击唤醒 DX1 II", self)
        self._wake_btn.setProperty("role", "accent")
        self._wake_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._wake_btn.setMinimumSize(176, 36)
        self._wake_btn.clicked.connect(self.wake_requested.emit)
        layout.addWidget(self._wake_btn, 0, Qt.AlignmentFlag.AlignCenter)

        self.set_accent(accent_key)
        self.hide()

    def set_accent(self, accent_key: str) -> None:
        self._accent_key = get_accent(accent_key).key
        acc = get_accent(self._accent_key)
        self._icon_label.setPixmap(make_vector_icon("power", acc.primary, 26).pixmap(26, 26))
        self._icon_label.setStyleSheet(
            f"background-color: {acc.soft};"
            f"border: 1px solid {acc.border};"
            "border-radius: 24px;"
        )
        refresh_widget_style(self._wake_btn)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(0, 0, -1, -1)
        painter.setPen(QPen(QColor(COLORS["border_window"]), 1.0))
        painter.setBrush(QColor(250, 248, 251, 238))
        painter.drawRoundedRect(rect, 10, 10)


class MainWindow(FramelessCardWindow):
    """华硕 G-Helper 风格 Topping DX1 II 主悬浮控制面板。"""

    # 供 app.py / tray.py 联动的界面事件信号
    accent_changed = Signal(str)
    pinned_changed = Signal(bool)
    vu_pref_changed = Signal(bool, bool)  # (collapsed, display_muted)
    autostart_toggled = Signal(bool)
    extra_toggle_requested = Signal()
    panel_visibility_changed = Signal(bool)
    geometry_changed = Signal(QRect)

    # 跨线程安全桥接信号（controller 子线程 -> Qt 主线程）
    _sig_state = Signal(object)
    _sig_vu = Signal(object)
    _sig_toast = Signal(str, str)

    PANEL_WIDTH = 400

    def __init__(
        self,
        controller: Any = None,
        *,
        accent_key: str = DEFAULT_ACCENT,
        pinned: bool = False,
        vu_collapsed: bool = False,
        vu_muted: bool = False,
        autostart_enabled: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(
            accent_key=accent_key,
            corner_radius=12,
            draggable=True,
            stay_on_top=True,
            parent=parent,
        )
        self._controller = controller
        self._state: Any = None
        self._pinned = pinned
        self._vu_collapsed = vu_collapsed
        self._vu_muted = vu_muted
        self._autostart_enabled = autostart_enabled
        self._extra_visible = False
        self._modal_open = False
        self._allow_close = False
        self._panel_open_state = False
        self._last_auto_hide_at = 0.0
        self._is_extra_active_cb = lambda: False

        self.setFixedWidth(self.PANEL_WIDTH)
        self.root_layout.setContentsMargins(12, 10, 12, 10)
        self.root_layout.setSpacing(7)

        # 失焦延迟检查定时器，避免点击 Extra 窗或托盘瞬间闪烁
        self._blur_timer = QTimer(self)
        self._blur_timer.setSingleShot(True)
        self._blur_timer.setInterval(100)
        self._blur_timer.timeout.connect(self._check_auto_hide)

        # 跨线程信号绑定
        self._sig_state.connect(self.update_state)
        self._sig_vu.connect(self._apply_vu_frame)
        self._sig_toast.connect(self._on_controller_toast)

        self._build_ui()
        self.apply_accent(accent_key)
        self._apply_vu_prefs()
        self._sync_pin_visual()
        self._fit_height()

        if self._controller is not None:
            self.bind_controller(self._controller)

    # ------------------------------------------------------------------
    # Controller 绑定与线程安全回调桥接
    # ------------------------------------------------------------------

    def bind_controller(self, controller: Any) -> None:
        """绑定 Dx1iiController 并注册线程安全的状态/VU/Toast 监听器。"""
        self._controller = controller
        add_state = getattr(controller, "add_state_listener", None)
        if callable(add_state):
            add_state(self._on_state_from_thread)
        add_vu = getattr(controller, "add_vu_listener", None)
        if callable(add_vu):
            add_vu(self._on_vu_from_thread)
        add_toast = getattr(controller, "add_toast_listener", None)
        if callable(add_toast):
            add_toast(self._on_toast_from_thread)

        # 如果 controller 已有初始快照，立即渲染
        get_state = getattr(controller, "get_state", None)
        if callable(get_state):
            initial = get_state()
            if initial is not None:
                self.update_state(initial)
        elif hasattr(controller, "state") and controller.state is not None:
            self.update_state(controller.state)

    def _on_state_from_thread(self, state: Any) -> None:
        self._sig_state.emit(state)

    def _on_vu_from_thread(self, vu: Any) -> None:
        self._sig_vu.emit(vu)

    def _on_toast_from_thread(self, message: str, level: str = "info") -> None:
        self._sig_toast.emit(str(message), str(level or "info"))

    def _on_controller_toast(self, message: str, level: str) -> None:
        if self.isVisible():
            self.show_toast(message, level=level)

    def _call_ctrl(self, method_name: str, *args: Any, **kwargs: Any) -> Any:
        if self._controller is None:
            return None
        fn = getattr(self._controller, method_name, None)
        if callable(fn):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                self.show_toast(f"操作失败：{exc}", level="error")
        return None

    # ------------------------------------------------------------------
    # UI 构建（极简暗黑紧凑 G-Helper 卡片布局）
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self._build_header()
        self._build_vu_strip()
        self._build_offline_banner()

        # 中间控制区容器（支持屏幕较矮时优雅滚动 + 待机遮罩挂载）
        self._content_host = QWidget(self)
        host_layout = QVBoxLayout(self._content_host)
        host_layout.setContentsMargins(0, 0, 0, 0)
        host_layout.setSpacing(0)

        self._scroll = QScrollArea(self._content_host)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._cards_container = QWidget(self._scroll)
        self._cards_layout = QVBoxLayout(self._cards_container)
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(7)

        self._build_output_volume_card()
        self._build_input_peq_card()
        self._build_mic_card()
        self._build_scene_card()

        self._scroll.setWidget(self._cards_container)
        host_layout.addWidget(self._scroll)
        self.root_layout.addWidget(self._content_host, 1)

        # 待机遮罩覆盖在 _content_host 之上
        self._standby_overlay = StandbyOverlay(self.accent_key, self._content_host)
        self._standby_overlay.wake_requested.connect(lambda: self._call_ctrl("set_standby", False))

        self._build_footer()

    def _build_header(self) -> None:
        header = QWidget(self)
        row = QHBoxLayout(header)
        row.setContentsMargins(2, 0, 0, 0)
        row.setSpacing(5)

        self._status_dot = StatusDot(COLORS["text_muted"], size=8, parent=header)
        row.addWidget(self._status_dot)

        self._title_lbl = QLabel(DEVICE_MODEL_NAME, header)
        self._title_lbl.setProperty("role", "title")
        row.addWidget(self._title_lbl)

        self._rate_badge = QLabel("未连接", header)
        self._rate_badge.setProperty("role", "badge")
        row.addWidget(self._rate_badge)

        self._fw_badge = QLabel("", header)
        self._fw_badge.setProperty("role", "badge")
        self._fw_badge.hide()
        row.addWidget(self._fw_badge)

        row.addStretch(1)

        # VU 折叠/展开微型按钮
        self._btn_vu_toggle = QPushButton(header)
        self._btn_vu_toggle.setProperty("role", "icon")
        self._btn_vu_toggle.setCheckable(True)
        self._btn_vu_toggle.setFixedSize(24, 24)
        self._btn_vu_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_vu_toggle.setToolTip("展开 / 折叠实时 VU 电平条")
        self._btn_vu_toggle.clicked.connect(self._on_vu_toggle_clicked)
        row.addWidget(self._btn_vu_toggle)

        # 置顶图钉按钮
        self._btn_pin = QPushButton(header)
        self._btn_pin.setProperty("role", "icon")
        self._btn_pin.setCheckable(True)
        self._btn_pin.setChecked(self._pinned)
        self._btn_pin.setFixedSize(24, 24)
        self._btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_pin.setToolTip("置顶面板（点亮后失焦不自动隐藏）")
        self._btn_pin.clicked.connect(self._on_pin_clicked)
        row.addWidget(self._btn_pin)

        # 待机/唤醒电源按钮
        self._btn_power = QPushButton(header)
        self._btn_power.setProperty("role", "icon")
        self._btn_power.setFixedSize(24, 24)
        self._btn_power.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_power.setToolTip("待机 / 唤醒 DX1 II")
        self._btn_power.clicked.connect(self._on_power_clicked)
        row.addWidget(self._btn_power)

        # 隐藏到托盘关闭按钮
        self._btn_close = QPushButton(header)
        self._btn_close.setProperty("role", "icon")
        self._btn_close.setFixedSize(24, 24)
        self._btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_close.setToolTip("收起到系统托盘")
        self._btn_close.clicked.connect(self.hide_panel)
        row.addWidget(self._btn_close)

        self.root_layout.addWidget(header)

    def _build_vu_strip(self) -> None:
        self._vu_meter = MiniVuMeter(self)
        self._vu_meter.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._vu_meter.customContextMenuRequested.connect(self._show_vu_context_menu)
        self.root_layout.addWidget(self._vu_meter)

    def _build_offline_banner(self) -> None:
        self._offline_banner = QFrame(self)
        self._offline_banner.setProperty("subcard", True)
        row = QHBoxLayout(self._offline_banner)
        row.setContentsMargins(10, 7, 10, 7)
        row.setSpacing(8)

        self._offline_dot = StatusDot(COLORS["warning"], size=7, parent=self._offline_banner)
        self._offline_dot.set_pulsing(True)
        row.addWidget(self._offline_dot)

        t1 = QLabel("未检测到 TOPPING DX1 II · 正在静默扫描重连...", self._offline_banner)
        t1.setStyleSheet(f"font-size: 11.5px; font-weight: 500; color: {COLORS['text_primary']};")
        row.addWidget(t1, 1)

        self.root_layout.addWidget(self._offline_banner)

    def _build_output_volume_card(self) -> None:
        # 卡片头右侧：0dB 固定开关
        fixed_wrap = QWidget(self)
        fixed_row = QHBoxLayout(fixed_wrap)
        fixed_row.setContentsMargins(0, 0, 0, 0)
        fixed_row.setSpacing(6)
        self._lbl_fixed = QLabel("0dB 固定", fixed_wrap)
        self._lbl_fixed.setProperty("role", "muted")
        self._lbl_fixed.setToolTip("开启后 LO/OPT 固定满幅 0 dB 输出，自动关闭 HP 耳机输出")
        self._sw_fixed = ToggleSwitch(False, self.accent_key, fixed_wrap)
        self._sw_fixed.setToolTip("开启 / 关闭固定 0 dB 满幅输出")
        self._sw_fixed.clicked.connect(self._on_fixed_toggled)
        fixed_row.addWidget(self._lbl_fixed)
        fixed_row.addWidget(self._sw_fixed)

        self._card_output = SectionCard("输出与主音量", right_widget=fixed_wrap, parent=self._cards_container)

        # 行 1：独立多选输出路由胶囊（HP / LO / OPT）
        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        self._btn_out_hp = PillButton("耳机 HP", checkable=True, parent=self._card_output)
        self._btn_out_lo = PillButton("线路 LO", checkable=True, parent=self._card_output)
        self._btn_out_opt = PillButton("光纤 OPT", checkable=True, parent=self._card_output)
        self._btn_out_hp.setToolTip("独立开关耳机输出 (Headphone Out)")
        self._btn_out_lo.setToolTip("独立开关线路输出 (RCA Line Out)")
        self._btn_out_opt.setToolTip("独立开关光纤输出 (Optical Out)")
        self._btn_out_hp.clicked.connect(lambda: self._on_output_bit_clicked(OUTPUT_BIT_HP))
        self._btn_out_lo.clicked.connect(lambda: self._on_output_bit_clicked(OUTPUT_BIT_LO))
        self._btn_out_opt.clicked.connect(lambda: self._on_output_bit_clicked(OUTPUT_BIT_OPT))
        out_row.addWidget(self._btn_out_hp)
        out_row.addWidget(self._btn_out_lo)
        out_row.addWidget(self._btn_out_opt)
        self._card_output.body_layout.addLayout(out_row)

        # 行 2：模拟/光纤音量调节目标 + 联动开关（仅同时开启模拟+光纤且非固定 0dB 时显示）
        self._dual_vol_bar = QWidget(self._card_output)
        dual_row = QHBoxLayout(self._dual_vol_bar)
        dual_row.setContentsMargins(0, 0, 0, 0)
        dual_row.setSpacing(6)

        self._seg_vol_target = SegmentedControl(
            [("analog", "模拟音量"), ("opt", "光纤音量")],
            accent_key=self.accent_key,
            compact=True,
            parent=self._dual_vol_bar,
        )
        self._seg_vol_target.selection_changed.connect(
            lambda val: self._call_ctrl("set_control_target", str(val))
        )
        dual_row.addWidget(self._seg_vol_target, 1)

        self._btn_vol_link = PillButton("联动", checkable=True, parent=self._dual_vol_bar)
        self._btn_vol_link.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_vol_link.setFixedWidth(74)
        self._btn_vol_link.setMinimumHeight(26)
        self._btn_vol_link.setToolTip("开启后同步调节模拟与光纤输出音量")
        self._btn_vol_link.clicked.connect(
            lambda checked: self._call_ctrl("set_volume_linked", bool(checked))
        )
        dual_row.addWidget(self._btn_vol_link)
        self._dual_vol_bar.hide()
        self._card_output.body_layout.addWidget(self._dual_vol_bar)

        # 行 3：醒目主音量数值 + 静音 + 步进 +/-
        vol_top = QHBoxLayout()
        vol_top.setSpacing(6)

        self._lbl_volume = QLabel("--.- dB", self._card_output)
        self._lbl_volume.setProperty("role", "volume")
        vol_top.addWidget(self._lbl_volume)

        self._lbl_vol_tag = QLabel("", self._card_output)
        self._lbl_vol_tag.setProperty("role", "badgeAccent")
        self._lbl_vol_tag.hide()
        vol_top.addWidget(self._lbl_vol_tag)

        vol_top.addStretch(1)

        self._btn_mute = QPushButton(self._card_output)
        self._btn_mute.setProperty("role", "mute")
        self._btn_mute.setCheckable(True)
        self._btn_mute.setFixedSize(30, 26)
        self._btn_mute.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_mute.setToolTip("静音 / 取消静音当前调节目标")
        self._btn_mute.clicked.connect(lambda: self._call_ctrl("toggle_mute"))
        vol_top.addWidget(self._btn_mute)

        self._btn_vol_down = QPushButton("−", self._card_output)
        self._btn_vol_down.setProperty("role", "mini")
        self._btn_vol_down.setFixedSize(26, 26)
        self._btn_vol_down.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_vol_down.setToolTip("降低音量一格（支持在滑块上滚轮微调）")
        self._btn_vol_down.clicked.connect(lambda: self._call_ctrl("step_main_volume", -1))
        vol_top.addWidget(self._btn_vol_down)

        self._btn_vol_up = QPushButton("+", self._card_output)
        self._btn_vol_up.setProperty("role", "mini")
        self._btn_vol_up.setFixedSize(26, 26)
        self._btn_vol_up.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_vol_up.setToolTip("提高音量一格（支持在滑块上滚轮微调）")
        self._btn_vol_up.clicked.connect(lambda: self._call_ctrl("step_main_volume", 1))
        vol_top.addWidget(self._btn_vol_up)

        self._card_output.body_layout.addLayout(vol_top)

        # 行 4：高颜值滚轮微调音量滑块 (0..108 精确映射 DX1 II 步进)
        self._slider_volume = AccentSlider(
            0,
            len(VOLUME_RAW_STEPS) - 1,
            0,
            accent_key=self.accent_key,
            wheel_step=1,
            parent=self._card_output,
        )
        self._slider_volume.setToolTip("拖拽或使用鼠标滚轮调节主音量（-99.0 dB ~ 0.0 dB）")
        self._slider_volume.user_value_changed.connect(self._on_volume_slider_changed)
        self._card_output.body_layout.addWidget(self._slider_volume)

        # 行 5：耳机增益分段胶囊
        gain_row = QHBoxLayout()
        gain_row.setSpacing(8)
        gain_lbl = QLabel("耳机增益", self._card_output)
        gain_lbl.setProperty("role", "secondary")
        gain_lbl.setFixedWidth(54)
        gain_row.addWidget(gain_lbl)

        self._seg_gain = SegmentedControl(
            [(item.value, item.label) for item in GAIN_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._card_output,
        )
        self._seg_gain.selection_changed.connect(
            lambda val: self._call_ctrl("set_high_gain", bool(val))
        )
        gain_row.addWidget(self._seg_gain, 1)
        self._card_output.body_layout.addLayout(gain_row)

        self._cards_layout.addWidget(self._card_output)

    def _build_input_peq_card(self) -> None:
        self._lbl_lock_hint = QLabel("未锁定", self)
        self._lbl_lock_hint.setProperty("role", "muted")
        self._card_input_peq = SectionCard(
            "输入与机内 PEQ",
            right_widget=self._lbl_lock_hint,
            parent=self._cards_container,
        )

        # 行 1：输入源 USB / OPT（带锁定绿点）
        in_row = QHBoxLayout()
        in_row.setSpacing(6)
        in_lbl = QLabel("输入", self._card_input_peq)
        in_lbl.setProperty("role", "secondary")
        in_lbl.setFixedWidth(34)
        in_row.addWidget(in_lbl)

        self._input_buttons: dict[str, PillButton] = {}
        for item in INPUT_OPTIONS:
            btn = PillButton(item.label, checkable=True, parent=self._card_input_peq)
            btn.set_full_text(item.label, item.tooltip)
            btn.setMinimumHeight(27)
            btn.clicked.connect(lambda _c=False, v=item.value: self._on_input_clicked(v))
            in_row.addWidget(btn)
            self._input_buttons[item.value] = btn
        self._card_input_peq.body_layout.addLayout(in_row)

        # 行 2：PEQ 预设 OFF / EQ1 / EQ2 / EQ3（自动省略号 + 全名 Tooltip）
        eq_row = QHBoxLayout()
        eq_row.setSpacing(5)
        eq_lbl = QLabel("PEQ", self._card_input_peq)
        eq_lbl.setProperty("role", "secondary")
        eq_lbl.setFixedWidth(34)
        eq_row.addWidget(eq_lbl)

        self._eq_buttons: dict[int, PillButton] = {}
        for idx, text in ((0, "OFF"), (1, "EQ1"), (2, "EQ2"), (3, "EQ3")):
            btn = PillButton(text, checkable=True, parent=self._card_input_peq)
            btn.setMinimumHeight(27)
            btn.clicked.connect(lambda _c=False, i=idx: self._on_eq_clicked(i))
            if idx == 0:
                btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                btn.setFixedWidth(48)
                eq_row.addWidget(btn)
            else:
                btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                eq_row.addWidget(btn, 1)
            self._eq_buttons[idx] = btn
        self._card_input_peq.body_layout.addLayout(eq_row)

        # 行 3：PEQ 路由（模拟 / 光纤 / 全部）
        route_row = QHBoxLayout()
        route_row.setSpacing(6)
        route_lbl = QLabel("路由", self._card_input_peq)
        route_lbl.setProperty("role", "secondary")
        route_lbl.setFixedWidth(34)
        route_row.addWidget(route_lbl)

        self._seg_peq_route = SegmentedControl(
            [(item.value, item.display_short) for item in PEQ_ROUTE_OPTIONS],
            accent_key=self.accent_key,
            compact=True,
            parent=self._card_input_peq,
        )
        for item in PEQ_ROUTE_OPTIONS:
            self._seg_peq_route.set_item_tooltip(item.value, item.tooltip)
        self._seg_peq_route.selection_changed.connect(
            lambda val: self._call_ctrl("set_peq_route", str(val))
        )
        route_row.addWidget(self._seg_peq_route, 1)
        self._card_input_peq.body_layout.addLayout(route_row)

        self._cards_layout.addWidget(self._card_input_peq)

    def _build_mic_card(self) -> None:
        self._card_mic = SectionCard("", margins=(11, 8, 11, 8), spacing=4, parent=self._cards_container)

        row = QHBoxLayout()
        row.setSpacing(7)

        self._btn_mic_mute = QPushButton(self._card_mic)
        self._btn_mic_mute.setProperty("role", "mute")
        self._btn_mic_mute.setCheckable(True)
        self._btn_mic_mute.setFixedSize(28, 26)
        self._btn_mic_mute.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_mic_mute.setToolTip("硬件麦克风静音开关")
        self._btn_mic_mute.clicked.connect(lambda: self._call_ctrl("toggle_mic_mute"))
        row.addWidget(self._btn_mic_mute)

        self._lbl_mic_title = QLabel("麦克风", self._card_mic)
        self._lbl_mic_title.setProperty("role", "secondary")
        self._lbl_mic_title.setFixedWidth(40)
        row.addWidget(self._lbl_mic_title)

        self._slider_mic = AccentSlider(
            0,
            100,
            0,
            accent_key=self.accent_key,
            wheel_step=2,
            parent=self._card_mic,
        )
        self._slider_mic.setToolTip("调节硬件麦克风增益（0–100%，支持滚轮微调）")
        self._slider_mic.user_value_changed.connect(
            lambda val: self._on_mic_slider_changed(val)
        )
        row.addWidget(self._slider_mic, 1)

        self._lbl_mic_val = QLabel("0%", self._card_mic)
        self._lbl_mic_val.setProperty("role", "mono")
        self._lbl_mic_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._lbl_mic_val.setFixedWidth(36)
        row.addWidget(self._lbl_mic_val)

        self._card_mic.body_layout.addLayout(row)

        self._lbl_mic_reason = QLabel("", self._card_mic)
        self._lbl_mic_reason.setProperty("role", "muted")
        self._lbl_mic_reason.hide()
        self._card_mic.body_layout.addWidget(self._lbl_mic_reason)

        self._cards_layout.addWidget(self._card_mic)

    def _build_scene_card(self) -> None:
        hint = QLabel("单击调用 · 右侧保存", self)
        hint.setProperty("role", "muted")
        self._card_scene = SectionCard(
            "场景预设",
            right_widget=hint,
            margins=(11, 8, 11, 9),
            spacing=6,
            parent=self._cards_container,
        )

        row = QHBoxLayout()
        row.setSpacing(6)
        self._scene_call_btns: dict[int, PillButton] = {}
        self._scene_save_btns: dict[int, QPushButton] = {}

        for item in SCENE_SLOT_OPTIONS:
            slot = int(item.value)
            group = QHBoxLayout()
            group.setContentsMargins(0, 0, 0, 0)
            group.setSpacing(3)

            call_btn = PillButton(item.display_short, checkable=True, parent=self._card_scene)
            call_btn.setMinimumHeight(27)
            call_btn.setToolTip(f"单击调用{item.label}")
            call_btn.clicked.connect(lambda _c=False, s=slot: self._on_scene_call_clicked(s))
            group.addWidget(call_btn, 1)
            self._scene_call_btns[slot] = call_btn

            save_btn = QPushButton(self._card_scene)
            save_btn.setProperty("role", "mini")
            save_btn.setFixedSize(26, 27)
            save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            save_btn.setToolTip(f"保存当前设置到 {item.display_short}")
            save_btn.clicked.connect(lambda _c=False, s=slot: self._on_scene_save_clicked(s))
            group.addWidget(save_btn)
            self._scene_save_btns[slot] = save_btn

            row.addLayout(group, 1)

        self._card_scene.body_layout.addLayout(row)
        self._cards_layout.addWidget(self._card_scene)

    def _build_footer(self) -> None:
        footer = QWidget(self)
        row = QHBoxLayout(footer)
        row.setContentsMargins(0, 2, 0, 0)
        row.setSpacing(8)

        self._btn_extra = QPushButton("更多设置", footer)
        self._btn_extra.setProperty("role", "ghost")
        self._btn_extra.setCheckable(True)
        self._btn_extra.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_extra.setFixedHeight(28)
        self._btn_extra.setToolTip("打开 / 收起高级设置侧边面板 (Extra)")
        self._btn_extra.clicked.connect(lambda: self.extra_toggle_requested.emit())
        row.addWidget(self._btn_extra)

        self._chk_autostart = AccentCheckBox(
            "开机自启",
            checked=self._autostart_enabled,
            accent_key=self.accent_key,
            parent=footer,
        )
        self._chk_autostart.toggled.connect(self.autostart_toggled.emit)
        row.addWidget(self._chk_autostart)

        row.addStretch(1)

        self._btn_footer_reconnect = QPushButton("重连", footer)
        self._btn_footer_reconnect.setProperty("role", "mini")
        self._btn_footer_reconnect.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_footer_reconnect.setFixedHeight(24)
        self._btn_footer_reconnect.setToolTip("立即重新扫描并连接 DX1 II")
        self._btn_footer_reconnect.clicked.connect(self._on_reconnect_clicked)
        self._btn_footer_reconnect.hide()
        row.addWidget(self._btn_footer_reconnect)

        self._accent_picker = AccentPicker(self.accent_key, footer)
        self._accent_picker.accent_selected.connect(self._on_accent_picked)
        row.addWidget(self._accent_picker)

        self.root_layout.addWidget(footer)

    # ------------------------------------------------------------------
    # 主题强调色与矢量图标同步
    # ------------------------------------------------------------------

    def apply_accent(self, accent_key: str) -> None:
        super().apply_accent(accent_key)
        if hasattr(self, "_btn_close"):
            self._refresh_icons()

    def _refresh_icons(self) -> None:
        acc = get_accent(self.accent_key)
        muted_col = COLORS["text_secondary"]
        bright_col = COLORS["text_primary"]

        self._btn_close.setIcon(make_vector_icon("close", muted_col, 13))
        self._btn_close.setIconSize(QSize(13, 13))

        standby = bool(getattr(self._state, "standby", False)) if self._state else False
        power_col = COLORS["warning"] if standby else muted_col
        self._btn_power.setIcon(make_vector_icon("power", power_col, 14))
        self._btn_power.setIconSize(QSize(14, 14))

        self._sync_pin_visual()

        vu_col = acc.primary if not self._vu_collapsed else muted_col
        self._btn_vu_toggle.setIcon(make_vector_icon("vu", vu_col, 14))
        self._btn_vu_toggle.setIconSize(QSize(14, 14))

        # 输出胶囊小图标（禁用柔和灰 / 选中深粉 / 未选柔灰紫）
        dis_col = COLORS["text_disabled"]
        hp_col = dis_col if not self._btn_out_hp.isEnabled() else (acc.text_on_soft if self._btn_out_hp.isChecked() else muted_col)
        lo_col = dis_col if not self._btn_out_lo.isEnabled() else (acc.text_on_soft if self._btn_out_lo.isChecked() else muted_col)
        opt_col = dis_col if not self._btn_out_opt.isEnabled() else (acc.text_on_soft if self._btn_out_opt.isChecked() else muted_col)
        link_col = dis_col if not self._btn_vol_link.isEnabled() else (acc.text_on_soft if self._btn_vol_link.isChecked() else muted_col)

        self._btn_out_hp.setIcon(make_vector_icon("headphones", hp_col, 13))
        self._btn_out_hp.setIconSize(QSize(13, 13))
        self._btn_out_lo.setIcon(make_vector_icon("lineout", lo_col, 13))
        self._btn_out_lo.setIconSize(QSize(13, 13))
        self._btn_out_opt.setIcon(make_vector_icon("optical", opt_col, 13))
        self._btn_out_opt.setIconSize(QSize(13, 13))

        self._btn_vol_link.setIcon(make_vector_icon("link", link_col, 13))
        self._btn_vol_link.setIconSize(QSize(13, 13))

        self._btn_extra.setIcon(make_vector_icon("settings", acc.text_on_soft if self._extra_visible else muted_col, 13))
        self._btn_extra.setIconSize(QSize(13, 13))

        for btn in self._scene_save_btns.values():
            btn.setIcon(make_vector_icon("save", muted_col if btn.isEnabled() else dis_col, 12))
            btn.setIconSize(QSize(12, 12))

        self._refresh_mute_icons()

    def _refresh_mute_icons(self) -> None:
        dis_col = COLORS["text_disabled"]
        is_muted = self._btn_mute.isChecked()
        mute_col = dis_col if not self._btn_mute.isEnabled() else (COLORS["danger_text"] if is_muted else COLORS["text_primary"])
        self._btn_mute.setIcon(
            make_vector_icon("speaker_mute" if is_muted else "speaker", mute_col, 14)
        )
        self._btn_mute.setIconSize(QSize(14, 14))

        mic_muted = self._btn_mic_mute.isChecked()
        mic_col = dis_col if not self._btn_mic_mute.isEnabled() else (COLORS["danger_text"] if mic_muted else COLORS["text_primary"])
        self._btn_mic_mute.setIcon(
            make_vector_icon("mic_mute" if mic_muted else "mic", mic_col, 14)
        )
        self._btn_mic_mute.setIconSize(QSize(14, 14))

    def _sync_pin_visual(self) -> None:
        acc = get_accent(self.accent_key)
        blocked = self._btn_pin.blockSignals(True)
        self._btn_pin.setChecked(self._pinned)
        self._btn_pin.blockSignals(blocked)
        icon_name = "pin_filled" if self._pinned else "pin"
        icon_col = acc.primary if self._pinned else COLORS["text_secondary"]
        self._btn_pin.setIcon(make_vector_icon(icon_name, icon_col, 14))
        self._btn_pin.setIconSize(QSize(14, 14))

    # ------------------------------------------------------------------
    # 外部协调接口（供 app.py / tray.py / ExtraWindow 调用）
    # ------------------------------------------------------------------

    def set_extra_state(self, visible: bool) -> None:
        self._extra_visible = visible
        blocked = self._btn_extra.blockSignals(True)
        self._btn_extra.setChecked(visible)
        self._btn_extra.blockSignals(blocked)
        self._refresh_icons()

    def set_extra_active_checker(self, checker) -> None:
        self._is_extra_active_cb = checker

    def set_autostart_checked(self, enabled: bool) -> None:
        self._autostart_enabled = enabled
        self._chk_autostart.set_checked_silently(enabled)

    def prepare_for_quit(self) -> None:
        """应用真正退出前解除 closeEvent 拦截。"""
        self._allow_close = True

    def position_near_tray(self, tray_rect: Optional[QRect] = None) -> None:
        """定位到任务栏工作区右下角留 10px 边距（兼容多屏、任意任务栏边与 DPI 缩放）。"""
        self._fit_height()
        screen = None
        if tray_rect is not None and tray_rect.isValid() and not tray_rect.isEmpty():
            screen = QGuiApplication.screenAt(tray_rect.center())
        if screen is None:
            screen = QGuiApplication.screenAt(QCursor.pos())
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return

        avail = screen.availableGeometry()
        margin = 10
        max_h = max(360, avail.height() - margin * 2)
        if self.height() > max_h:
            self.setFixedHeight(max_h)

        x = avail.right() - self.width() - margin + 1
        y = avail.bottom() - self.height() - margin + 1
        x = max(avail.left() + margin, min(x, avail.right() - self.width() - margin + 1))
        y = max(avail.top() + margin, min(y, avail.bottom() - self.height() - margin + 1))
        self.move(x, y)

    def show_panel(self, tray_rect: Optional[QRect] = None) -> None:
        self._last_auto_hide_at = 0.0
        self.position_near_tray(tray_rect)
        self.show()
        self.raise_()
        self.activateWindow()
        self._panel_open_state = True
        self._update_vu_subscription()
        self.panel_visibility_changed.emit(True)

    def hide_panel(self) -> None:
        if self.isVisible():
            self.hide()
        self._on_panel_hidden_cleanup()

    def _on_panel_hidden_cleanup(self) -> None:
        self._vu_meter.set_active(False)
        self._call_ctrl("set_vu_wanted", False)
        if self._panel_open_state:
            self._panel_open_state = False
            self.panel_visibility_changed.emit(False)

    def toggle_panel(self, tray_rect: Optional[QRect] = None) -> None:
        if self.isVisible():
            self.hide_panel()
            return
        # 防止未置顶状态下左键点托盘图标时任务栏先抢焦触发失焦自动隐藏，紧接着又重新弹出
        if (time.monotonic() - self._last_auto_hide_at) < 0.28:
            self._last_auto_hide_at = 0.0
            return
        self.show_panel(tray_rect)

    def _fit_height(self) -> None:
        """根据当前可见卡片紧凑贴合窗口高度，屏幕较矮时自动限制并开启滚轮。"""
        self._cards_layout.activate()
        self._cards_container.setFixedWidth(self.PANEL_WIDTH - 24)
        self._cards_container.adjustSize()
        cards_h = max(
            self._cards_container.sizeHint().height(),
            self._cards_layout.totalMinimumSize().height(),
        )
        # 计算头尾、VU 和离线横幅高度
        chrome_h = 20  # 上下边距 (10 + 10)
        chrome_h += 28 + 7  # header + spacing
        if not self._vu_collapsed and not self._vu_meter.isHidden():
            chrome_h += self._vu_meter.height() + 7
        if not self._offline_banner.isHidden():
            chrome_h += self._offline_banner.sizeHint().height() + 7
        chrome_h += 32 + 7  # footer + spacing

        ideal_h = chrome_h + cards_h + 4
        screen = QGuiApplication.screenAt(self.pos()) or QGuiApplication.primaryScreen()
        max_h = 740
        if screen is not None:
            avail_h = screen.availableGeometry().height()
            if avail_h >= 480:
                max_h = avail_h - 24

        target_h = min(ideal_h, max_h)
        needs_scroll = ideal_h > max_h
        self._cards_container.setFixedWidth(self.PANEL_WIDTH - (32 if needs_scroll else 24))
        self.setMinimumHeight(min(target_h, 420))
        self.setMaximumHeight(max_h)
        self.resize(self.PANEL_WIDTH, target_h)
        self._sync_standby_overlay_geometry()

    def _sync_standby_overlay_geometry(self) -> None:
        if hasattr(self, "_standby_overlay") and hasattr(self, "_content_host"):
            self._standby_overlay.setGeometry(self._content_host.rect())

    def _update_vu_subscription(self) -> None:
        want = self.isVisible() and (not self._vu_collapsed) and (not self._vu_muted)
        self._call_ctrl("set_vu_wanted", want)

    # ------------------------------------------------------------------
    # 设备状态与实时 VU 渲染
    # ------------------------------------------------------------------

    def update_state(self, state: Any) -> None:
        """根据最新 DeviceState 全量刷新主面板所有控件（不回发设备命令）。"""
        self._state = state
        connected = bool(getattr(state, "connected", False))
        standby = bool(getattr(state, "standby", False))
        is_busy = bool(getattr(state, "is_device_busy", False))
        sync_status = str(getattr(state, "sync_status", "ready" if connected else "disconnected"))
        active = connected and not standby and not is_busy
        protocol_mode = str(getattr(state, "protocol_mode", "next") or "next")
        is_next = protocol_mode == "next"

        # 1. 顶栏状态灯、采样率、固件版本
        if not connected:
            self._status_dot.set_color(COLORS["text_muted"])
            self._status_dot.set_pulsing(True)
            self._rate_badge.setText("未连接")
            self._rate_badge.setProperty("role", "badge")
        elif standby:
            self._status_dot.set_color(COLORS["warning"])
            self._status_dot.set_pulsing(False)
            self._rate_badge.setText("待机中")
            self._rate_badge.setProperty("role", "badge")
        elif is_busy:
            ui_state = str(getattr(state, "device_ui_state", ""))
            self._status_dot.set_color(COLORS["warning"])
            self._status_dot.set_pulsing(True)
            self._rate_badge.setText(DEVICE_UI_STATE_LABELS.get(ui_state, "设备忙碌"))
            self._rate_badge.setProperty("role", "badge")
        elif sync_status == "syncing":
            self._status_dot.set_color(COLORS["success"])
            self._status_dot.set_pulsing(True)
            sr_text = self._extract_sample_rate(state)
            sr_locked = bool(sr_text and sr_text != "未锁定")
            self._rate_badge.setText(sr_text if sr_locked else "同步中...")
            self._rate_badge.setProperty("role", "badgeOk" if sr_locked else "badge")
        else:
            self._status_dot.set_color(COLORS["success"])
            self._status_dot.set_pulsing(False)
            sr_text = self._extract_sample_rate(state)
            sr_locked = bool(sr_text and sr_text != "未锁定")
            if sr_locked:
                self._rate_badge.setText(sr_text)
                self._rate_badge.setProperty("role", "badgeOk")
            else:
                self._rate_badge.setText("未锁定")
                self._rate_badge.setProperty("role", "badge")
        refresh_widget_style(self._rate_badge)

        fw = str(getattr(state, "software_version", "") or "").strip()
        if connected and fw:
            self._fw_badge.setText(fw if fw.lower().startswith("v") else f"v{fw}")
            self._fw_badge.show()
        else:
            self._fw_badge.hide()

        self._btn_power.setEnabled(connected and not is_busy)
        self._btn_power.setToolTip("唤醒 DX1 II" if standby else "让 DX1 II 进入待机")

        # 离线横幅与重连按钮
        was_offline = self._offline_banner.isVisible()
        self._offline_banner.setVisible(not connected)
        self._offline_dot.set_pulsing(not connected)
        self._btn_footer_reconnect.setVisible(not connected)

        # 待机遮罩
        self._standby_overlay.setVisible(connected and standby)
        if connected and standby:
            self._sync_standby_overlay_geometry()
            self._standby_overlay.raise_()

        # 卡片整区可用态
        self._cards_container.setEnabled(active)

        # 2. 输出与主音量卡片
        output_mask = int(getattr(state, "output_mask", 0))
        fixed_0db = bool(getattr(state, "fixed_0db", False))
        has_hp = bool(output_mask & OUTPUT_BIT_HP)
        has_lo = bool(output_mask & OUTPUT_BIT_LO)
        has_opt = bool(output_mask & OUTPUT_BIT_OPT)
        has_analog = has_hp or has_lo

        self._sw_fixed.set_checked_silently(fixed_0db)
        self._sw_fixed.setEnabled(active and is_next)

        self._btn_out_hp.set_checked_silently(has_hp)
        self._btn_out_hp.setEnabled(active and not fixed_0db)
        self._btn_out_hp.setToolTip(
            "0 dB 固定输出模式下不可启用耳机输出" if fixed_0db else "独立开关耳机输出 (HP)"
        )
        self._btn_out_lo.set_checked_silently(has_lo)
        self._btn_out_lo.setEnabled(active)
        self._btn_out_opt.set_checked_silently(has_opt)
        self._btn_out_opt.setEnabled(active and is_next)

        # 模拟/光纤双音量控制目标 & 联动开关
        can_link = bool(getattr(state, "can_link_volume", has_analog and has_opt and not fixed_0db))
        can_switch_target = bool(getattr(state, "can_switch_control_target", can_link and not getattr(state, "volume_linked", False)))
        show_dual = can_link and is_next
        dual_changed = show_dual != self._dual_vol_bar.isVisible()
        self._dual_vol_bar.setVisible(show_dual)

        control_target = str(getattr(state, "effective_control_target", None) or getattr(state, "control_target", "analog") or "analog")
        volume_linked = bool(getattr(state, "volume_linked", False))
        self._seg_vol_target.set_value(control_target, emit=False)
        self._seg_vol_target.setEnabled(active and can_switch_target)
        self._seg_vol_target.setToolTip(
            "已开启音量联动，取消联动后可分别选择调节目标" if (show_dual and volume_linked) else "选择音量滑块与旋钮的调节目标"
        )
        self._btn_vol_link.set_checked_silently(volume_linked)
        self._btn_vol_link.setEnabled(active and can_link)

        # 当前活动音量与静音态（直接对齐 DeviceState 派生属性）
        is_opt_target = control_target == "opt"
        is_muted = bool(getattr(state, "main_muted", False))
        vol_raw = self._extract_active_volume_raw(state, output_mask, control_target)

        if not connected:
            self._lbl_volume.setText("--.- dB")
            self._lbl_volume.setProperty("role", "volume")
            self._lbl_vol_tag.hide()
        elif fixed_0db:
            self._lbl_volume.setText("0.0 dB")
            self._lbl_volume.setProperty("role", "volumeMuted" if is_muted else "volume")
            self._lbl_vol_tag.setText("静音 · FIXED" if is_muted else "FIXED")
            self._lbl_vol_tag.show()
        elif is_muted:
            self._lbl_volume.setText(format_volume_raw(vol_raw))
            self._lbl_volume.setProperty("role", "volumeMuted")
            self._lbl_vol_tag.setText("静音")
            self._lbl_vol_tag.show()
        else:
            self._lbl_volume.setText(format_volume_raw(vol_raw))
            self._lbl_volume.setProperty("role", "volume")
            if show_dual:
                self._lbl_vol_tag.setText("联动" if volume_linked else ("光纤" if is_opt_target else "模拟"))
                self._lbl_vol_tag.show()
            else:
                self._lbl_vol_tag.hide()
        refresh_widget_style(self._lbl_volume)

        vol_editable = active and not fixed_0db
        self._btn_mute.setEnabled(active)
        blocked = self._btn_mute.blockSignals(True)
        self._btn_mute.setChecked(is_muted)
        self._btn_mute.blockSignals(blocked)

        self._btn_vol_down.setEnabled(vol_editable)
        self._btn_vol_up.setEnabled(vol_editable)
        self._slider_volume.setEnabled(vol_editable)
        self._slider_volume.set_muted_style(is_muted)
        self._slider_volume.set_value_silently(
            len(VOLUME_RAW_STEPS) - 1 if fixed_0db else volume_raw_to_slider_index(vol_raw)
        )

        # 耳机增益
        high_gain = bool(getattr(state, "high_gain", False))
        gain_enabled = active and has_hp and not fixed_0db
        self._seg_gain.setEnabled(gain_enabled)
        self._seg_gain.set_value(high_gain, emit=False)
        self._seg_gain.setToolTip(
            "仅开启耳机输出 (HP) 且非固定 0 dB 时可切换增益" if not gain_enabled else ""
        )

        # 3. 输入源与机内 PEQ
        cur_input = str(getattr(state, "input_source", "usb") or "usb")
        usb_locked = bool(getattr(state, "usb_locked", False))
        opt_locked = bool(getattr(state, "opt_locked", False))

        self._input_buttons["usb"].set_checked_silently(cur_input == "usb")
        self._input_buttons["usb"].set_dot_color(COLORS["success"] if (connected and usb_locked) else None)
        self._input_buttons["opt"].set_checked_silently(cur_input == "opt")
        self._input_buttons["opt"].set_dot_color(COLORS["success"] if (connected and opt_locked) else None)

        active_locked = usb_locked if cur_input == "usb" else opt_locked
        self._lbl_lock_hint.setText("信号已锁定" if (connected and active_locked) else ("未锁定" if connected else ""))

        # PEQ 槽位与真实名称
        eq_idx = int(getattr(state, "eq_index", 0) or 0)
        peq_names: Sequence[str] = getattr(state, "peq_names", ()) or ()
        for idx, btn in self._eq_buttons.items():
            btn.set_checked_silently(eq_idx == idx)
            if idx == 0:
                btn.set_full_text("OFF", "关闭机内本地 PEQ 均衡器")
            else:
                raw_name = str(peq_names[idx - 1]).strip() if len(peq_names) >= idx else ""
                display = raw_name or f"EQ{idx}"
                tip = f"EQ{idx}：{raw_name}" if raw_name else f"启用机内预设 EQ{idx}"
                btn.set_full_text(display, tip)

        peq_route = str(getattr(state, "peq_route", "analog") or "analog")
        self._seg_peq_route.setEnabled(active and is_next)
        self._seg_peq_route.set_value(peq_route, emit=False)

        # 4. 硬件麦克风（兼容 DeviceState.mic: MicState 嵌套对象）
        mic_obj = getattr(state, "mic", None)
        if mic_obj is not None:
            mic_mode = str(getattr(mic_obj, "mode", "probing"))
            mic_supported = bool(getattr(mic_obj, "supported", False)) and is_next
            mic_blocked_opt = bool(getattr(mic_obj, "opt_input_blocked", False))
            mic_can_ctrl = bool(getattr(mic_obj, "can_control", False)) and is_next
            mic_muted = bool(getattr(mic_obj, "muted", False))
            mic_vol = int(getattr(mic_obj, "volume", 0) or 0)
            mic_gain_ready = bool(getattr(mic_obj, "gain_ready", False))
        else:
            mic_mode = "device" if is_next else "legacy"
            mic_supported = bool(getattr(state, "mic_supported", True)) and is_next
            mic_blocked_opt = bool(getattr(state, "mic_blocked_by_opt", cur_input == "opt"))
            mic_can_ctrl = mic_supported and not mic_blocked_opt
            mic_muted = bool(getattr(state, "mic_muted", False))
            mic_vol = int(getattr(state, "mic_volume", 0) or 0)
            mic_gain_ready = True

        mic_enabled = active and mic_can_ctrl
        self._btn_mic_mute.setEnabled(mic_enabled)
        blocked = self._btn_mic_mute.blockSignals(True)
        self._btn_mic_mute.setChecked(mic_muted)
        self._btn_mic_mute.blockSignals(blocked)

        self._slider_mic.setEnabled(mic_enabled)
        self._slider_mic.set_muted_style(mic_muted)
        self._slider_mic.set_value_silently(mic_vol if connected else 0)
        self._lbl_mic_val.setText(f"{mic_vol}%" if (connected and mic_supported) else "--%")

        mic_reason = ""
        if connected:
            if not is_next or mic_mode in ("legacy", "unavailable") or (mic_mode != "probing" and not mic_supported):
                mic_reason = "当前固件模式不支持硬件麦克风控制"
            elif mic_blocked_opt:
                mic_reason = "光纤输入模式下硬件麦克风暂不可用，请切换至 USB 输入"
            elif mic_mode == "probing":
                mic_reason = "正在探测硬件麦克风状态..."
            elif mic_supported and not mic_gain_ready:
                mic_reason = "硬件麦克风未就绪"
        reason_changed = bool(mic_reason) != self._lbl_mic_reason.isVisible()
        self._lbl_mic_reason.setText(mic_reason)
        self._lbl_mic_reason.setVisible(bool(mic_reason))

        # VU 麦克风通道可见性
        self._vu_meter.set_mic_visible(is_next and mic_supported and not mic_blocked_opt)
        if not active:
            self._vu_meter.reset()

        # 5. 场景预设 C1 / C2 / C3
        cur_scene = getattr(state, "current_scene", None)
        for slot, btn in self._scene_call_btns.items():
            btn.set_checked_silently(cur_scene == slot)
            btn.setEnabled(active and is_next)
        for slot, btn in self._scene_save_btns.items():
            btn.setEnabled(active and is_next)

        self._refresh_icons()

        if was_offline != self._offline_banner.isVisible() or dual_changed or reason_changed:
            self._fit_height()

    def _apply_vu_frame(self, vu: Any) -> None:
        if not self.isVisible() or self._vu_collapsed or self._vu_muted:
            return
        # 优先解析 protocol.device_state.VuSnapshot 嵌套结构
        left_ch = getattr(vu, "left", None)
        right_ch = getattr(vu, "right", None)
        mic_ch = getattr(vu, "mic", None)
        if hasattr(left_ch, "height") and hasattr(right_ch, "height"):
            left = 0.0 if getattr(left_ch, "muted", False) else float(left_ch.height)
            right = 0.0 if getattr(right_ch, "muted", False) else float(right_ch.height)
            mic = 0.0 if (mic_ch is None or getattr(mic_ch, "muted", False)) else float(mic_ch.height)
            l_clip = bool(getattr(left_ch, "overload", False))
            r_clip = bool(getattr(right_ch, "overload", False))
            m_clip = bool(getattr(mic_ch, "overload", False)) if mic_ch is not None else False
        elif isinstance(vu, dict):
            left = float(vu.get("left", 0.0) or 0.0)
            right = float(vu.get("right", 0.0) or 0.0)
            mic = float(vu.get("mic", 0.0) or 0.0)
            l_clip = bool(vu.get("left_overload", vu.get("left_clip", False)))
            r_clip = bool(vu.get("right_overload", vu.get("right_clip", False)))
            m_clip = bool(vu.get("mic_overload", vu.get("mic_clip", False)))
        else:
            left = float(getattr(vu, "left", 0.0) or 0.0)
            right = float(getattr(vu, "right", 0.0) or 0.0)
            mic = float(getattr(vu, "mic", 0.0) or 0.0)
            l_clip = bool(getattr(vu, "left_overload", False))
            r_clip = bool(getattr(vu, "right_overload", False))
            m_clip = bool(getattr(vu, "mic_overload", False))

        self._vu_meter.set_levels(
            left,
            right,
            mic,
            left_clip=l_clip,
            right_clip=r_clip,
            mic_clip=m_clip,
        )

    @staticmethod
    def _extract_sample_rate(state: Any) -> str:
        val = getattr(state, "sample_rate_text", None)
        if isinstance(val, str) and val.strip():
            return val.strip()
        fmt = str(getattr(state, "sample_format", "") or "").strip()
        sr = getattr(state, "sample_rate", None)
        if fmt and sr:
            return f"{fmt} {sr}"
        return fmt

    @staticmethod
    def _extract_active_volume_raw(state: Any, output_mask: int, control_target: str) -> int:
        for attr in ("main_volume_raw", "active_volume_raw"):
            direct = getattr(state, attr, None)
            if direct is not None:
                return int(direct)
        has_hp = bool(output_mask & OUTPUT_BIT_HP)
        has_lo = bool(output_mask & OUTPUT_BIT_LO)
        has_opt = bool(output_mask & OUTPUT_BIT_OPT)
        if (control_target == "opt" and has_opt) or (not (has_hp or has_lo) and has_opt):
            return int(getattr(state, "opt_volume", 0) or 0)
        if has_hp and has_lo:
            return int(getattr(state, "lo_hp_volume", getattr(state, "hp_volume", 0)) or 0)
        if has_hp:
            return int(getattr(state, "hp_volume", 0) or 0)
        if has_lo:
            return int(getattr(state, "lo_volume", 0) or 0)
        return int(getattr(state, "opt_volume", 0) or 0)

    # ------------------------------------------------------------------
    # 交互事件处理
    # ------------------------------------------------------------------

    def _on_pin_clicked(self) -> None:
        self._pinned = self._btn_pin.isChecked()
        self._sync_pin_visual()
        self.pinned_changed.emit(self._pinned)
        self.show_toast("已置顶，失焦不会自动隐藏" if self._pinned else "已取消置顶", level="info", duration_ms=1500)

    def _on_power_clicked(self) -> None:
        standby = bool(getattr(self._state, "standby", False)) if self._state else False
        self._call_ctrl("set_standby", not standby)

    def _on_reconnect_clicked(self) -> None:
        self.show_toast("正在重新扫描 Topping DX1 II...", level="info", duration_ms=1500)
        self._call_ctrl("reconnect")

    def _on_vu_toggle_clicked(self) -> None:
        self._vu_collapsed = not self._vu_collapsed
        self._apply_vu_prefs()
        self.vu_pref_changed.emit(self._vu_collapsed, self._vu_muted)
        self._fit_height()

    def _apply_vu_prefs(self) -> None:
        self._vu_meter.set_collapsed(self._vu_collapsed)
        self._vu_meter.setVisible(not self._vu_collapsed)
        self._vu_meter.set_display_muted(self._vu_muted)
        blocked = self._btn_vu_toggle.blockSignals(True)
        self._btn_vu_toggle.setChecked(not self._vu_collapsed)
        self._btn_vu_toggle.blockSignals(blocked)
        self._refresh_icons()
        self._update_vu_subscription()

    def _show_vu_context_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(build_stylesheet(self.accent_key))
        apply_win11_rounded_corners(menu, prefer_small=True)

        act_mute = QAction("恢复 VU 电平显示" if self._vu_muted else "静音 / 暂停 VU 显示", menu)
        act_mute.triggered.connect(self._toggle_vu_mute)
        menu.addAction(act_mute)

        act_hide = QAction("折叠隐藏 VU 电平条", menu)
        act_hide.triggered.connect(self._on_vu_toggle_clicked)
        menu.addAction(act_hide)

        menu.exec(self._vu_meter.mapToGlobal(pos))

    def _toggle_vu_mute(self) -> None:
        self._vu_muted = not self._vu_muted
        self._apply_vu_prefs()
        self.vu_pref_changed.emit(self._vu_collapsed, self._vu_muted)

    def _on_output_bit_clicked(self, bit: int) -> None:
        cur_mask = int(getattr(self._state, "output_mask", 0)) if self._state else 0
        if (cur_mask & bit) and ((cur_mask ^ bit) == 0):
            # 恢复勾选态并提示至少保留 1 路
            self._sync_output_buttons_from_mask(cur_mask)
            self.show_toast("至少需要保留 1 路输出", level="warning")
            return
        self._call_ctrl("toggle_output_bit", bit)

    def _sync_output_buttons_from_mask(self, mask: int) -> None:
        self._btn_out_hp.set_checked_silently(bool(mask & OUTPUT_BIT_HP))
        self._btn_out_lo.set_checked_silently(bool(mask & OUTPUT_BIT_LO))
        self._btn_out_opt.set_checked_silently(bool(mask & OUTPUT_BIT_OPT))

    def _on_fixed_toggled(self, checked: bool) -> None:
        # 先把开关还原到原状态，等待确认弹窗通过后再下发
        self._sw_fixed.set_checked_silently(not checked)
        self.confirm_and_set_fixed_0db(checked)

    def confirm_and_set_fixed_0db(self, target: bool) -> None:
        """弹出轻量安全确认框，确认后切换固定 0 dB 输出。"""
        title = DIALOG_TEXTS["fixed_enable_title"] if target else DIALOG_TEXTS["fixed_disable_title"]
        body = DIALOG_TEXTS["fixed_enable_body"] if target else DIALOG_TEXTS["fixed_disable_body"]
        self._modal_open = True
        try:
            ok = ConfirmDialog.ask(
                title,
                body,
                confirm_text="确认开启 0 dB" if target else "确认关闭",
                cancel_text="取消",
                danger=target,
                accent_key=self.accent_key,
                parent=self if self.isVisible() else None,
            )
        finally:
            self._modal_open = False
        if ok:
            self._call_ctrl("set_fixed_0db", target)

    def _on_volume_slider_changed(self, idx: int) -> None:
        raw = slider_index_to_volume_raw(idx)
        self._lbl_volume.setText(format_volume_raw(raw))
        self._call_ctrl("set_main_volume_raw", raw)

    def _on_input_clicked(self, value: str) -> None:
        for k, btn in self._input_buttons.items():
            btn.set_checked_silently(k == value)
        self._call_ctrl("set_input", value)

    def _on_eq_clicked(self, idx: int) -> None:
        for k, btn in self._eq_buttons.items():
            btn.set_checked_silently(k == idx)
        self._call_ctrl("set_eq_index", idx)

    def _on_mic_slider_changed(self, value: int) -> None:
        self._lbl_mic_val.setText(f"{value}%")
        self._call_ctrl("set_mic_volume", int(value))

    def _on_scene_call_clicked(self, slot: int) -> None:
        for k, btn in self._scene_call_btns.items():
            btn.set_checked_silently(k == slot)
        self._call_ctrl("call_scene", slot)

    def _on_scene_save_clicked(self, slot: int) -> None:
        scene_name = f"C{slot + 1}"
        fixed_0db = bool(getattr(self._state, "fixed_0db", False)) if self._state else False
        warn = DIALOG_TEXTS["scene_save_fixed_warning"] if fixed_0db else ""
        self._modal_open = True
        try:
            ok = ConfirmDialog.ask(
                DIALOG_TEXTS["scene_save_title"].format(scene=scene_name),
                DIALOG_TEXTS["scene_save_body"].format(scene=scene_name),
                warning=warn,
                confirm_text=f"保存到 {scene_name}",
                cancel_text="取消",
                danger=fixed_0db,
                accent_key=self.accent_key,
                parent=self,
            )
        finally:
            self._modal_open = False
        if ok:
            self._call_ctrl("save_scene", slot)

    def _on_accent_picked(self, accent_key: str) -> None:
        self.apply_accent(accent_key)
        self.accent_changed.emit(accent_key)

    # ------------------------------------------------------------------
    # 窗口事件（失焦自动隐藏、拖动联动 Extra、待机遮罩同步）
    # ------------------------------------------------------------------

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self._blur_timer.start()

    def _check_auto_hide(self) -> None:
        if not self.isVisible():
            return
        if self._pinned or self._modal_open or self._extra_visible:
            return
        if self.isActiveWindow() or self._is_extra_active_cb():
            return
        self._last_auto_hide_at = time.monotonic()
        self.hide_panel()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._allow_close:
            self.hide_panel()
            event.ignore()
            return
        self._on_panel_hidden_cleanup()
        super().closeEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self._on_panel_hidden_cleanup()

    def moveEvent(self, event) -> None:  # type: ignore[override]
        super().moveEvent(event)
        self.geometry_changed.emit(self.frameGeometry())

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._sync_standby_overlay_geometry()
        self.geometry_changed.emit(self.frameGeometry())

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.key() == Qt.Key.Key_Escape and not self._pinned:
            self.hide_panel()
            event.accept()
            return
        super().keyPressEvent(event)
