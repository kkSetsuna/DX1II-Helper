"""G-Helper 风格公共自定义控件库（供主面板 main_window 与扩展面板 extra_window 共用）。"""

from __future__ import annotations

from typing import Any, Callable, Iterable, List, Optional, Tuple

from PySide6.QtCore import (
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .theme import (
    ACCENTS,
    COLORS,
    DEFAULT_ACCENT,
    apply_win11_rounded_corners,
    build_stylesheet,
    get_accent,
    get_mono_font,
)


def refresh_widget_style(widget: QWidget) -> None:
    """在修改动态属性后强制刷新 QSS。"""
    style = widget.style()
    if style is not None:
        style.unpolish(widget)
        style.polish(widget)
    widget.update()


class ToastOverlay(QLabel):
    """窗口内底部悬浮轻提示胶囊（自动渐隐消失，不遮挡操作）。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(
        self,
        message: str,
        level: str = "info",
        duration_ms: int = 2200,
    ) -> None:
        if not message:
            return
        border_map = {
            "info": "#DFCFE2",
            "success": "#4ADE80",
            "warning": "#FBBF24",
            "error": "#FB7185",
        }
        bg_map = {
            "info": "rgba(255, 255, 255, 248)",
            "success": "rgba(236, 253, 245, 250)",
            "warning": "rgba(255, 251, 235, 250)",
            "error": "rgba(255, 241, 242, 250)",
        }
        text_map = {
            "info": COLORS["text_primary"],
            "success": COLORS["success_text"],
            "warning": COLORS["warning_text"],
            "error": COLORS["danger_text"],
        }
        border = border_map.get(level, border_map["info"])
        bg = bg_map.get(level, bg_map["info"])
        fg = text_map.get(level, text_map["info"])
        self.setStyleSheet(
            f"background-color: {bg};"
            f"border: 1px solid {border};"
            f"border-radius: 8px;"
            f"padding: 6px 12px;"
            f"color: {fg};"
            f"font-size: 11.5px;"
            f"font-weight: 600;"
        )
        self.setText(message)
        self._reposition()
        self.raise_()
        self.show()
        self._timer.start(max(800, duration_ms))

    def _reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        max_w = max(180, parent.width() - 32)
        self.setMaximumWidth(max_w)
        self.adjustSize()
        w = min(max_w, max(120, self.width()))
        h = self.heightForWidth(w)
        if h <= 0:
            h = self.sizeHint().height()
        self.resize(w, h)
        x = (parent.width() - w) // 2
        y = max(12, parent.height() - h - 46)
        self.move(x, y)


class FramelessCardWindow(QWidget):
    """G-Helper 风格暗黑无边框圆角悬浮窗基类。

    特性：
    - FramelessWindowHint + Tool（不占任务栏按钮）+ 抗锯齿自绘 12px 圆角 + 1px 细腻描边
    - 统一管理当前强调色（apply_accent 自动传播到所有支持 set_accent 的子组件）
    - 支持标题区拖拽微调位置（draggable=True）
    - 内置 show_toast() 轻量提示条
    """

    def __init__(
        self,
        accent_key: str = DEFAULT_ACCENT,
        *,
        corner_radius: int = 12,
        draggable: bool = True,
        stay_on_top: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if stay_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        super().__init__(parent, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._corner_radius = corner_radius
        self._accent_key = accent_key
        self._draggable = draggable
        self._drag_pos: Optional[QPoint] = None
        self._drag_zone_height = 46

        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(12, 10, 12, 10)
        self.root_layout.setSpacing(8)

        self._toast = ToastOverlay(self)
        self.apply_accent(accent_key)

    @property
    def accent_key(self) -> str:
        return self._accent_key

    def apply_accent(self, accent_key: str) -> None:
        """切换强调色并传播到所有支持 set_accent 的子控件。"""
        self._accent_key = get_accent(accent_key).key
        self.setStyleSheet(build_stylesheet(self._accent_key))
        for child in self.findChildren(QWidget):
            setter = getattr(child, "set_accent", None)
            if callable(setter) and child is not self:
                setter(self._accent_key)
        self.update()

    def show_toast(
        self,
        message: str,
        level: str = "info",
        duration_ms: int = 2200,
    ) -> None:
        self._toast.show_message(message, level=level, duration_ms=duration_ms)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        apply_win11_rounded_corners(self)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._toast.isVisible():
            self._toast._reposition()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, self._corner_radius, self._corner_radius)
        painter.fillPath(path, QColor(COLORS["bg_window"]))
        painter.setPen(QPen(QColor(COLORS["border_window"]), 1.0))
        painter.drawPath(path)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if (
            self._draggable
            and event.button() == Qt.MouseButton.LeftButton
            and event.position().y() <= self._drag_zone_height
        ):
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            self._drag_pos is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)


class SectionCard(QFrame):
    """G-Helper 风格分组卡片容器（#222226 底色 + 10px 圆角 + 1px 细腻边框）。"""

    def __init__(
        self,
        title: str = "",
        right_widget: Optional[QWidget] = None,
        *,
        margins: Tuple[int, int, int, int] = (11, 9, 11, 10),
        spacing: int = 7,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("card", True)

        self._outer_layout = QVBoxLayout(self)
        self._outer_layout.setContentsMargins(*margins)
        self._outer_layout.setSpacing(spacing)

        self._header_widget = QWidget(self)
        self._header_layout = QHBoxLayout(self._header_widget)
        self._header_layout.setContentsMargins(0, 0, 0, 0)
        self._header_layout.setSpacing(6)

        self._title_label = QLabel(title, self._header_widget)
        self._title_label.setProperty("role", "section")
        self._header_layout.addWidget(self._title_label)
        self._header_layout.addStretch(1)

        self._right_widget: Optional[QWidget] = None
        if right_widget is not None:
            self.set_header_right(right_widget)

        self._outer_layout.addWidget(self._header_widget)
        if not title and right_widget is None:
            self._header_widget.hide()

        self.body_layout = QVBoxLayout()
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(spacing)
        self._outer_layout.addLayout(self.body_layout)

    def set_title(self, title: str) -> None:
        self._title_label.setText(title)
        self._header_widget.setVisible(bool(title) or self._right_widget is not None)

    def set_header_right(self, widget: QWidget) -> None:
        if self._right_widget is not None:
            self._header_layout.removeWidget(self._right_widget)
            self._right_widget.setParent(None)
        self._right_widget = widget
        self._header_layout.addWidget(widget)
        self._header_widget.show()


class StatusDot(QWidget):
    """小巧精致的状态指示灯（支持在线绿、待机琥珀、离线灰，以及重连呼吸动画）。"""

    def __init__(
        self,
        color: str = COLORS["text_muted"],
        size: int = 8,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self._dot_size = size
        self._pulse = False
        self._pulse_phase = 0
        self.setFixedSize(size + 4, size + 4)

        self._timer = QTimer(self)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._tick_pulse)

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def set_pulsing(self, pulsing: bool) -> None:
        if self._pulse == pulsing:
            return
        self._pulse = pulsing
        if pulsing:
            self._pulse_phase = 0
            self._timer.start()
        else:
            self._timer.stop()
            self.update()

    def _tick_pulse(self) -> None:
        self._pulse_phase = (self._pulse_phase + 1) % 20
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = self._dot_size / 2.0

        alpha = 255
        if self._pulse:
            # 三角波透明度 100..255
            step = abs(self._pulse_phase - 10)
            alpha = int(105 + step * 15)

        glow = QColor(self._color)
        glow.setAlpha(int(alpha * 0.28))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(cx, cy), r + 1.8, r + 1.8)

        core = QColor(self._color)
        core.setAlpha(alpha)
        painter.setBrush(core)
        painter.drawEllipse(QPointF(cx, cy), r, r)


class ToggleSwitch(QAbstractButton):
    """Win11 / G-Helper 风格紧凑胶囊滑动开关。"""

    def __init__(
        self,
        checked: bool = False,
        accent_key: str = DEFAULT_ACCENT,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(34, 18)
        self._accent_key = accent_key

    def set_accent(self, accent_key: str) -> None:
        self._accent_key = get_accent(accent_key).key
        self.update()

    def set_checked_silently(self, checked: bool) -> None:
        blocked = self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(blocked)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2.0

        acc = get_accent(self._accent_key)
        enabled = self.isEnabled()
        checked = self.isChecked()

        if not enabled:
            track_bg = QColor("#F3EEF5")
            track_border = QColor("#E4DBE7")
            knob_color = QColor("#CFC6D6")
        elif checked:
            track_bg = QColor(acc.hover if self.underMouse() else acc.primary)
            track_border = track_bg
            knob_color = QColor(acc.on_accent)
        else:
            track_bg = QColor("#E2D6E6" if self.underMouse() else "#EAE0EC")
            track_border = QColor("#CFC0D4" if self.underMouse() else "#D9CCDD")
            knob_color = QColor("#FFFFFF")

        painter.setPen(QPen(track_border, 1.0))
        painter.setBrush(track_bg)
        painter.drawRoundedRect(rect, radius, radius)

        knob_d = rect.height() - 6.0
        knob_y = rect.y() + 3.0
        knob_x = (rect.right() - knob_d - 3.0) if checked else (rect.x() + 3.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(knob_color)
        painter.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))


class AccentCheckBox(QAbstractButton):
    """G-Helper 风格高 DPI 自绘复选框（选中态绘制清晰抗锯齿对勾，支持 4 色强调色切换）。"""

    def __init__(
        self,
        text: str = "",
        checked: bool = False,
        accent_key: str = DEFAULT_ACCENT,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._accent_key = accent_key
        self.setMinimumHeight(20)
        self._update_size()

    def set_accent(self, accent_key: str) -> None:
        self._accent_key = get_accent(accent_key).key
        self.update()

    def set_checked_silently(self, checked: bool) -> None:
        blocked = self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(blocked)
        self.update()

    def setText(self, text: str) -> None:  # type: ignore[override]
        super().setText(text)
        self._update_size()

    def _update_size(self) -> None:
        fm = QFontMetrics(self.font())
        text_w = fm.horizontalAdvance(self.text()) if self.text() else 0
        self.setMinimumWidth(16 + (6 + text_w if text_w else 0) + 2)

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        text_w = fm.horizontalAdvance(self.text()) if self.text() else 0
        w = 16 + (6 + text_w if text_w else 0) + 2
        h = max(20, fm.height() + 4)
        return QSize(w, h)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        acc = get_accent(self._accent_key)
        enabled = self.isEnabled()
        checked = self.isChecked()
        hovered = self.underMouse()

        box_size = 15.0
        box_y = (self.height() - box_size) / 2.0
        box_rect = QRectF(0.5, box_y, box_size, box_size)

        if not enabled:
            bg = QColor(COLORS["bg_disabled"])
            border = QColor("#E6DDE9")
        elif checked:
            bg = QColor(acc.hover if hovered else acc.primary)
            border = bg
        else:
            bg = QColor("#FDFBFD" if hovered else "#FFFFFF")
            border = QColor(acc.primary if hovered else "#CFC2D4")

        painter.setPen(QPen(border, 1.1))
        painter.setBrush(bg)
        painter.drawRoundedRect(box_rect, 4.0, 4.0)

        if checked:
            check_color = QColor("#D6CDE0") if not enabled else QColor(acc.on_accent)
            pen = QPen(
                check_color,
                1.9,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            x0, y0 = box_rect.x(), box_rect.y()
            path = QPainterPath()
            path.moveTo(x0 + 3.6, y0 + 7.7)
            path.lineTo(x0 + 6.4, y0 + 10.6)
            path.lineTo(x0 + 11.4, y0 + 4.7)
            painter.drawPath(path)

        if self.text():
            text_color = (
                QColor(COLORS["text_disabled"])
                if not enabled
                else QColor(COLORS["text_primary"] if hovered else COLORS["text_secondary"])
            )
            painter.setPen(text_color)
            text_rect = QRectF(box_rect.right() + 6.0, 0.0, max(0.0, self.width() - box_rect.right() - 6.0), float(self.height()))
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())


class PillButton(QPushButton):
    """G-Helper 风格胶囊按钮：支持左侧状态小圆点、自动省略号与 tooltip 补全。"""

    def __init__(
        self,
        text: str = "",
        *,
        checkable: bool = True,
        solid: bool = False,
        dot_color: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(text, parent)
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("role", "pillSolid" if solid else "pill")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(29)

        self._full_text = text
        self._custom_tooltip: Optional[str] = None
        self._dot_color: Optional[QColor] = QColor(dot_color) if dot_color else None
        self._elide_enabled = True

    def set_full_text(self, text: str, tooltip: Optional[str] = None) -> None:
        """设置完整文字，宽度不足时自动省略号并在 tooltip 展示全文。"""
        self._full_text = text
        self._custom_tooltip = tooltip
        self._apply_elided_text()

    def set_dot_color(self, color: Optional[str]) -> None:
        """在按钮左侧显示/隐藏小状态点（如 USB/OPT 锁定绿点）。"""
        self._dot_color = QColor(color) if color else None
        self._apply_elided_text()
        self.update()

    def set_checked_silently(self, checked: bool) -> None:
        blocked = self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(blocked)
        self.update()

    def _apply_elided_text(self) -> None:
        if not self._elide_enabled:
            super().setText(self._full_text)
            if self._custom_tooltip is not None:
                self.setToolTip(self._custom_tooltip)
            return
        avail = max(24, self.width() - (24 if self._dot_color else 14))
        fm = QFontMetrics(self.font())
        elided = fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail)
        super().setText(("  " + elided) if self._dot_color else elided)
        if self._custom_tooltip:
            self.setToolTip(self._custom_tooltip)
        elif elided != self._full_text:
            self.setToolTip(self._full_text)
        else:
            self.setToolTip("")

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._apply_elided_text()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._dot_color is not None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            color = QColor(self._dot_color)
            if not self.isEnabled():
                color.setAlpha(90)
            painter.setBrush(color)
            r = 3.0
            cx = 10.5
            cy = self.height() / 2.0
            painter.drawEllipse(QPointF(cx, cy), r, r)


class SegmentedControl(QFrame):
    """紧凑分段胶囊选择器（用于增益、PEQ路由、亮度、Extra 标签栏等）。"""

    selection_changed = Signal(object)

    def __init__(
        self,
        options: Iterable[Tuple[Any, str]] = (),
        *,
        accent_key: str = DEFAULT_ACCENT,
        compact: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("segmented", True)
        self._accent_key = accent_key
        self._compact = compact
        self._buttons: List[Tuple[Any, QPushButton]] = []
        self._current_value: Any = None
        self._dots: dict[Any, Optional[str]] = {}

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(3, 3, 3, 3)
        self._layout.setSpacing(3)

        if options:
            self.set_options(options)

    def set_accent(self, accent_key: str) -> None:
        self._accent_key = get_accent(accent_key).key
        for _, btn in self._buttons:
            refresh_widget_style(btn)

    def set_options(self, options: Iterable[Tuple[Any, str]]) -> None:
        """重新构建选项列表。"""
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._buttons.clear()

        for val, label in options:
            btn = _SegmentItemButton(label, self)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("role", "segment")
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setMinimumHeight(24 if self._compact else 27)
            btn.clicked.connect(lambda _checked=False, v=val: self._on_item_clicked(v))
            self._layout.addWidget(btn)
            self._buttons.append((val, btn))

        self.set_value(self._current_value, emit=False)

    def value(self) -> Any:
        return self._current_value

    def set_value(self, value: Any, emit: bool = False) -> None:
        self._current_value = value
        for val, btn in self._buttons:
            blocked = btn.blockSignals(True)
            btn.setChecked(val == value)
            btn.blockSignals(blocked)
        if emit:
            self.selection_changed.emit(value)

    def set_item_text(self, value: Any, text: str, tooltip: Optional[str] = None) -> None:
        for val, btn in self._buttons:
            if val == value and isinstance(btn, _SegmentItemButton):
                btn.set_full_text(text, tooltip)
                break

    def set_item_tooltip(self, value: Any, tooltip: str) -> None:
        for val, btn in self._buttons:
            if val == value:
                btn.setToolTip(tooltip)
                break

    def set_item_dot(self, value: Any, color: Optional[str]) -> None:
        self._dots[value] = color
        for val, btn in self._buttons:
            if val == value and isinstance(btn, _SegmentItemButton):
                btn.set_dot_color(color)
                break

    def set_item_enabled(self, value: Any, enabled: bool) -> None:
        for val, btn in self._buttons:
            if val == value:
                btn.setEnabled(enabled)
                break

    def _on_item_clicked(self, value: Any) -> None:
        if value == self._current_value:
            # 保持当前选中态不被点灭
            self.set_value(value, emit=False)
            return
        self.set_value(value, emit=True)


class _SegmentItemButton(QPushButton):
    """SegmentedControl 内部子项按钮，支持文字自动省略与可选状态小圆点。"""

    def __init__(self, text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self._full_text = text
        self._custom_tooltip: Optional[str] = None
        self._dot_color: Optional[QColor] = None

    def set_full_text(self, text: str, tooltip: Optional[str] = None) -> None:
        self._full_text = text
        self._custom_tooltip = tooltip
        self._update_elide()

    def set_dot_color(self, color: Optional[str]) -> None:
        self._dot_color = QColor(color) if color else None
        self._update_elide()
        self.update()

    def _update_elide(self) -> None:
        avail = max(20, self.width() - (20 if self._dot_color else 10))
        fm = QFontMetrics(self.font())
        elided = fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail)
        super().setText(("  " + elided) if self._dot_color else elided)
        if self._custom_tooltip:
            self.setToolTip(self._custom_tooltip)
        elif elided != self._full_text:
            self.setToolTip(self._full_text)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_elide()

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._dot_color is not None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            color = QColor(self._dot_color)
            if not self.isEnabled():
                color.setAlpha(90)
            painter.setBrush(color)
            painter.drawEllipse(QPointF(9.0, self.height() / 2.0), 2.8, 2.8)


class AccentSlider(QWidget):
    """高颜值自绘水平滑块（支持点按定位、滚轮微调、居中双极平衡模式与静音暗淡态）。

    信号：
    - `user_value_changed(int)`：仅用户拖动/点按/滚轮/按键修改时触发（不会由 set_value_silently 误触发）
    - `valueChanged(int)`：与 QSlider 兼容，值变更时触发
    - `dragging_changed(bool)`：按下/释放拖拽状态通知
    """

    user_value_changed = Signal(int)
    valueChanged = Signal(int)
    dragging_changed = Signal(bool)

    def __init__(
        self,
        minimum: int = 0,
        maximum: int = 100,
        value: int = 0,
        *,
        accent_key: str = DEFAULT_ACCENT,
        center_zero: bool = False,
        wheel_step: int = 1,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._min = minimum
        self._max = max(minimum, maximum)
        self._value = self._clamp(value)
        self._accent_key = accent_key
        self._center_zero = center_zero
        self._wheel_step = max(1, wheel_step)
        self._single_step = max(1, wheel_step)
        self._muted_style = False
        self._dragging = False
        self._hovered = False

        self.setFixedHeight(22)
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.WheelFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def minimum(self) -> int:
        return self._min

    def maximum(self) -> int:
        return self._max

    def value(self) -> int:
        return self._value

    def is_dragging(self) -> bool:
        return self._dragging

    def setRange(self, minimum: int, maximum: int) -> None:
        self._min = minimum
        self._max = max(minimum, maximum)
        self._value = self._clamp(self._value)
        self.update()

    def setSingleStep(self, step: int) -> None:
        self._single_step = max(1, step)
        self._wheel_step = max(1, step)

    def set_accent(self, accent_key: str) -> None:
        self._accent_key = get_accent(accent_key).key
        self.update()

    def set_muted_style(self, muted: bool) -> None:
        if self._muted_style != muted:
            self._muted_style = muted
            self.update()

    def setValue(self, value: int) -> None:
        clamped = self._clamp(value)
        if clamped != self._value:
            self._value = clamped
            self.valueChanged.emit(clamped)
            self.update()

    def set_value_silently(self, value: int) -> None:
        """从设备状态回填数值（不触发 user_value_changed，也不会打断拖拽）。"""
        if self._dragging:
            return
        clamped = self._clamp(value)
        if clamped != self._value:
            self._value = clamped
            self.update()

    def _clamp(self, val: int) -> int:
        return max(self._min, min(self._max, int(val)))

    def _track_rect(self) -> QRectF:
        pad = 8.0
        track_h = 4.5
        y = (self.height() - track_h) / 2.0
        return QRectF(pad, y, max(1.0, self.width() - pad * 2.0), track_h)

    def _value_to_x(self, val: int) -> float:
        tr = self._track_rect()
        span = self._max - self._min
        if span <= 0:
            return tr.left()
        ratio = (val - self._min) / float(span)
        return tr.left() + ratio * tr.width()

    def _x_to_value(self, x: float) -> int:
        tr = self._track_rect()
        if tr.width() <= 0 or self._max <= self._min:
            return self._min
        ratio = max(0.0, min(1.0, (x - tr.left()) / tr.width()))
        return self._clamp(round(self._min + ratio * (self._max - self._min)))

    def _apply_user_value(self, val: int) -> None:
        clamped = self._clamp(val)
        if clamped != self._value:
            self._value = clamped
            self.valueChanged.emit(clamped)
            self.user_value_changed.emit(clamped)
            self.update()

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self.isEnabled():
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self.dragging_changed.emit(True)
            self._apply_user_value(self._x_to_value(event.position().x()))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            self._apply_user_value(self._x_to_value(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.dragging_changed.emit(False)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self.isEnabled():
            event.ignore()
            return
        delta = event.angleDelta().y()
        if delta == 0:
            event.ignore()
            return
        step = self._wheel_step if delta > 0 else -self._wheel_step
        self._apply_user_value(self._value + step)
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self.isEnabled():
            return
        key = event.key()
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Up):
            self._apply_user_value(self._value + self._single_step)
            event.accept()
            return
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Down):
            self._apply_user_value(self._value - self._single_step)
            event.accept()
            return
        if key == Qt.Key.Key_Home:
            self._apply_user_value(self._min)
            event.accept()
            return
        if key == Qt.Key.Key_End:
            self._apply_user_value(self._max)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        tr = self._track_rect()
        radius = tr.height() / 2.0

        enabled = self.isEnabled()
        acc = get_accent(self._accent_key)

        # 轨道底色（白底浅粉灰槽）
        track_bg = QColor("#F1EAF3" if not enabled else "#EAE0EC")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_bg)
        painter.drawRoundedRect(tr, radius, radius)

        # 居中平衡中线刻度
        if self._center_zero and self._min < 0 < self._max:
            zero_x = self._value_to_x(0)
            painter.setPen(QPen(QColor("#C7B7CE"), 1.2))
            painter.drawLine(QPointF(zero_x, tr.top() - 3.0), QPointF(zero_x, tr.bottom() + 3.0))

        # 激活填充条
        if not enabled:
            fill_color = QColor("#D5C9DA")
        elif self._muted_style:
            fill_color = QColor("#B9AEC2")
        else:
            fill_color = QColor(acc.hover if (self._hovered or self._dragging) else acc.primary)

        knob_x = self._value_to_x(self._value)
        if self._center_zero and self._min < 0 < self._max:
            zero_x = self._value_to_x(0)
            left = min(zero_x, knob_x)
            width = abs(knob_x - zero_x)
            if width > 0.5:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill_color)
                painter.drawRoundedRect(QRectF(left, tr.top(), width, tr.height()), radius, radius)
        else:
            width = max(0.0, knob_x - tr.left())
            if width > 0.5:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill_color)
                painter.drawRoundedRect(QRectF(tr.left(), tr.top(), width, tr.height()), radius, radius)

        # 滑块圆点 Thumb（纯白圆钮 + 粉色精致外描边 + 粉芯，在白底上极富立体感）
        cy = tr.center().y()
        outer_r = 7.0 if (self._hovered or self._dragging) and enabled else 6.2
        inner_r = 3.0 if enabled else 2.2

        if enabled:
            painter.setPen(QPen(fill_color, 1.5))
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawEllipse(QPointF(knob_x, cy), outer_r, outer_r)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill_color)
            painter.drawEllipse(QPointF(knob_x, cy), inner_r, inner_r)
        else:
            painter.setPen(QPen(QColor("#D5C9DA"), 1.1))
            painter.setBrush(QColor("#FAF8FB"))
            painter.drawEllipse(QPointF(knob_x, cy), 5.2, 5.2)


class MiniVuMeter(QWidget):
    """极薄精致的 3 通道（L / R / MIC）实时 VU 电平条（支持平滑衰减、峰值保持、削波红点与折叠）。"""

    collapse_toggled = Signal(bool)
    mute_display_toggled = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._targets = [0.0, 0.0, 0.0]
        self._levels = [0.0, 0.0, 0.0]
        self._peaks = [0.0, 0.0, 0.0]
        self._peak_hold = [0, 0, 0]
        self._clips = [False, False, False]
        self._mic_visible = True
        self._active = False
        self._display_muted = False
        self._collapsed = False
        self._accent_key = DEFAULT_ACCENT

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._update_height()
        self.setToolTip("实时 VU 电平表（右键可静音或折叠）")

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(25)  # ~40fps 极轻 CPU 占用
        self._anim_timer.timeout.connect(self._step_animation)

    def set_collapsed(self, collapsed: bool) -> None:
        if self._collapsed == collapsed:
            return
        self._collapsed = collapsed
        self._update_height()
        if collapsed:
            self._anim_timer.stop()
        self.update()

    def set_accent(self, accent_key: str) -> None:
        self._accent_key = get_accent(accent_key).key
        self.update()

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_display_muted(self, muted: bool) -> None:
        self._display_muted = muted
        if muted:
            self._targets = [0.0, 0.0, 0.0]
            self._clips = [False, False, False]
        self.update()

    def is_display_muted(self) -> bool:
        return self._display_muted

    def set_active(self, active: bool) -> None:
        self._active = active
        if not active:
            self._targets = [0.0, 0.0, 0.0]
            self._clips = [False, False, False]
            if not self._anim_timer.isActive() and any(v > 0.002 for v in self._levels):
                self._anim_timer.start()
        self.update()

    def set_mic_visible(self, visible: bool) -> None:
        if self._mic_visible != visible:
            self._mic_visible = visible
            self._update_height()
            self.update()

    def set_levels(
        self,
        left: float,
        right: float,
        mic: float = 0.0,
        *,
        left_clip: bool = False,
        right_clip: bool = False,
        mic_clip: bool = False,
        mic_visible: Optional[bool] = None,
    ) -> None:
        """更新目标电平（0.0 ~ 1.0）。"""
        if mic_visible is not None and mic_visible != self._mic_visible:
            self._mic_visible = mic_visible
            self._update_height()

        if self._display_muted or self._collapsed:
            return

        vals = [
            max(0.0, min(1.0, float(left))),
            max(0.0, min(1.0, float(right))),
            max(0.0, min(1.0, float(mic))),
        ]
        clips = [bool(left_clip), bool(right_clip), bool(mic_clip)]
        for i in range(3):
            self._targets[i] = vals[i]
            if vals[i] >= self._levels[i]:
                self._levels[i] = vals[i]
            if vals[i] >= self._peaks[i]:
                self._peaks[i] = vals[i]
                self._peak_hold[i] = 18
            self._clips[i] = clips[i]

        self._active = True
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()

    def reset(self) -> None:
        self._targets = [0.0, 0.0, 0.0]
        self._levels = [0.0, 0.0, 0.0]
        self._peaks = [0.0, 0.0, 0.0]
        self._peak_hold = [0, 0, 0]
        self._clips = [False, False, False]
        self._anim_timer.stop()
        self.update()

    def _update_height(self) -> None:
        if self._collapsed:
            self.setFixedHeight(0)
        else:
            rows = 3 if self._mic_visible else 2
            self.setFixedHeight(rows * 11 + 10)

    def _step_animation(self) -> None:
        moving = False
        for i in range(3):
            tgt = 0.0 if (self._display_muted or not self._active) else self._targets[i]
            cur = self._levels[i]
            if cur > tgt:
                cur = max(tgt, cur - max(0.025, (cur - tgt) * 0.22))
                self._levels[i] = cur
                moving = True
            elif cur < tgt:
                cur = min(tgt, cur + (tgt - cur) * 0.55)
                self._levels[i] = cur
                moving = True

            if self._peak_hold[i] > 0:
                self._peak_hold[i] -= 1
                moving = True
            elif self._peaks[i] > self._levels[i]:
                self._peaks[i] = max(self._levels[i], self._peaks[i] - 0.018)
                moving = True

        if not moving and all(v <= 0.002 for v in self._levels) and all(p <= 0.002 for p in self._peaks):
            self._anim_timer.stop()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        if self._collapsed or self.height() <= 2:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 背景小条底板（洁净浅粉灰底板）
        bg_rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(COLORS["border_card"]), 1.0))
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawRoundedRect(bg_rect, 8.0, 8.0)

        channels = [("L", 0), ("R", 1)]
        if self._mic_visible:
            channels.append(("M", 2))

        font = get_mono_font(8, bold=True)
        painter.setFont(font)

        left_pad = 8.0
        label_w = 14.0
        clip_w = 10.0
        right_pad = 8.0
        bar_x = left_pad + label_w + 4.0
        bar_w = max(20.0, self.width() - bar_x - clip_w - right_pad)
        bar_h = 5.0

        y_start = 6.0
        row_step = 11.0

        for row_idx, (label, ch_idx) in enumerate(channels):
            cy = y_start + row_idx * row_step + bar_h / 2.0
            # 通道标签
            painter.setPen(QColor(COLORS["text_secondary"] if not self._display_muted else COLORS["text_disabled"]))
            painter.drawText(
                QRectF(left_pad, cy - 5.5, label_w, 11.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                label,
            )

            # 轨道槽（柔粉灰）
            track = QRectF(bar_x, cy - bar_h / 2.0, bar_w, bar_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#EFE6F1"))
            painter.drawRoundedRect(track, 2.5, 2.5)

            # 电平渐变条（白底高可读粉/翠/琥珀/玫红分段渐变）
            lvl = 0.0 if self._display_muted else self._levels[ch_idx]
            if lvl > 0.004:
                fill_w = max(3.0, bar_w * lvl)
                grad = QLinearGradient(bar_x, 0, bar_x + bar_w, 0)
                grad.setColorAt(0.0, QColor("#34D399"))
                grad.setColorAt(0.58, QColor("#16A34A"))
                grad.setColorAt(0.82, QColor("#F59E0B"))
                grad.setColorAt(1.0, QColor("#E11D48"))
                painter.setBrush(QBrush(grad))
                painter.drawRoundedRect(QRectF(bar_x, track.top(), fill_w, bar_h), 2.5, 2.5)

            # 峰值保持线（当前强调色 / 过载玫红，白底极清晰）
            peak = 0.0 if self._display_muted else self._peaks[ch_idx]
            if peak > 0.02:
                px = bar_x + bar_w * peak
                peak_col = QColor("#E11D48" if peak > 0.9 else get_accent(self._accent_key).primary)
                painter.setBrush(peak_col)
                painter.drawRect(QRectF(px - 1.0, track.top(), 2.0, bar_h))

            # 右侧削波指示灯
            clip_cx = self.width() - right_pad - 2.5
            clip_on = (not self._display_muted) and self._clips[ch_idx]
            painter.setBrush(QColor("#E11D48" if clip_on else "#E2D6E6"))
            painter.drawEllipse(QPointF(clip_cx, cy), 2.3, 2.3)


class SettingRow(QWidget):
    """通用单行设置项（左侧主/副标题 + 右侧控件，适合 Extra 面板快速排布）。"""

    def __init__(
        self,
        label: str,
        control: QWidget,
        *,
        subtitle: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(10)

        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 0, 0, 0)
        text_box.setSpacing(1)

        self.label = QLabel(label, self)
        self.label.setStyleSheet(f"color: {COLORS['text_primary']}; font-size: 12px;")
        text_box.addWidget(self.label)

        self.subtitle_label: Optional[QLabel] = None
        if subtitle:
            self.subtitle_label = QLabel(subtitle, self)
            self.subtitle_label.setProperty("role", "muted")
            text_box.addWidget(self.subtitle_label)

        layout.addLayout(text_box, 1)
        layout.addWidget(control, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.control = control


class _AccentDotButton(QAbstractButton):
    """单个强调色圆点按钮。"""

    def __init__(self, key: str, color: str, name: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.accent_key = key
        self._color = QColor(color)
        self.setCheckable(True)
        self.setFixedSize(18, 18)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"主题强调色：{name}")

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx = self.width() / 2.0
        cy = self.height() / 2.0

        if self.isChecked():
            painter.setPen(QPen(self._color.darker(110), 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(cx, cy), 7.2, 7.2)
        elif self.underMouse():
            painter.setPen(QPen(QColor("#C6B3CC"), 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(cx, cy), 7.2, 7.2)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QPointF(cx, cy), 4.8, 4.8)


class AccentPicker(QWidget):
    """G-Helper 风格 4 色主题强调色圆点选择器。"""

    accent_selected = Signal(str)

    def __init__(
        self,
        current_accent: str = DEFAULT_ACCENT,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._dots: List[_AccentDotButton] = []
        for key, preset in ACCENTS.items():
            dot = _AccentDotButton(key, preset.primary, preset.name, self)
            dot.clicked.connect(lambda _c=False, k=key: self._on_pick(k))
            layout.addWidget(dot)
            self._dots.append(dot)

        self.set_accent(current_accent)

    def set_accent(self, accent_key: str) -> None:
        resolved = get_accent(accent_key).key
        for dot in self._dots:
            blocked = dot.blockSignals(True)
            dot.setChecked(dot.accent_key == resolved)
            dot.blockSignals(blocked)
            dot.update()

    def _on_pick(self, key: str) -> None:
        self.set_accent(key)
        self.accent_selected.emit(key)


def make_vector_icon(
    name: str,
    color: str = COLORS["text_primary"],
    size: int = 16,
) -> "QIcon":
    """使用 QPainter 绘制高 DPI 清晰极简矢量单色图标，零外部图片资源依赖。

    支持名称：pin, pin_filled, power, close, speaker, speaker_mute,
    mic, mic_mute, save, settings, link, refresh, headphones, lineout, optical, vu.
    """
    from PySide6.QtGui import QIcon, QPixmap

    icon = QIcon()
    for scale in (1, 2):
        px = size * scale
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(float(scale))

        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = QColor(color)
        pen = QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        s = float(size)
        # 归一化 16x16 坐标系
        p.scale(s / 16.0, s / 16.0)

        if name in ("pin", "pin_filled"):
            if name == "pin_filled":
                p.setBrush(col)
            path = QPainterPath()
            path.moveTo(6.0, 2.5)
            path.lineTo(10.0, 2.5)
            path.lineTo(9.5, 6.5)
            path.lineTo(11.8, 8.8)
            path.lineTo(4.2, 8.8)
            path.lineTo(6.5, 6.5)
            path.closeSubpath()
            p.drawPath(path)
            p.drawLine(QPointF(8.0, 8.8), QPointF(8.0, 13.8))
        elif name == "power":
            p.drawLine(QPointF(8.0, 2.4), QPointF(8.0, 7.6))
            p.drawArc(QRectF(3.2, 3.6, 9.6, 9.6), 132 * 16, 276 * 16)
        elif name == "close":
            p.drawLine(QPointF(4.2, 4.2), QPointF(11.8, 11.8))
            p.drawLine(QPointF(11.8, 4.2), QPointF(4.2, 11.8))
        elif name == "speaker":
            path = QPainterPath()
            path.moveTo(2.5, 6.2)
            path.lineTo(5.0, 6.2)
            path.lineTo(8.3, 3.4)
            path.lineTo(8.3, 12.6)
            path.lineTo(5.0, 9.8)
            path.lineTo(2.5, 9.8)
            path.closeSubpath()
            p.setBrush(col)
            p.drawPath(path)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(8.5, 5.2, 3.4, 5.6), -50 * 16, 100 * 16)
            p.drawArc(QRectF(9.4, 3.4, 4.6, 9.2), -50 * 16, 100 * 16)
        elif name == "speaker_mute":
            path = QPainterPath()
            path.moveTo(2.2, 6.2)
            path.lineTo(4.7, 6.2)
            path.lineTo(7.9, 3.4)
            path.lineTo(7.9, 12.6)
            path.lineTo(4.7, 9.8)
            path.lineTo(2.2, 9.8)
            path.closeSubpath()
            p.setBrush(col)
            p.drawPath(path)
            p.drawLine(QPointF(10.0, 6.0), QPointF(13.8, 9.8))
            p.drawLine(QPointF(13.8, 6.0), QPointF(10.0, 9.8))
        elif name in ("mic", "mic_mute"):
            p.drawRoundedRect(QRectF(5.8, 2.2, 4.4, 6.8), 2.2, 2.2)
            p.drawArc(QRectF(3.8, 5.2, 8.4, 6.2), 180 * 16, 180 * 16)
            p.drawLine(QPointF(8.0, 11.4), QPointF(8.0, 13.8))
            p.drawLine(QPointF(5.8, 13.8), QPointF(10.2, 13.8))
            if name == "mic_mute":
                p.drawLine(QPointF(3.0, 2.8), QPointF(13.2, 13.0))
        elif name == "save":
            p.drawRoundedRect(QRectF(2.8, 2.8, 10.4, 10.4), 1.6, 1.6)
            p.drawRect(QRectF(5.2, 2.8, 5.4, 3.6))
            p.drawRect(QRectF(5.0, 8.6, 6.0, 4.6))
        elif name == "settings":
            p.drawEllipse(QPointF(8.0, 8.0), 2.4, 2.4)
            p.drawEllipse(QPointF(8.0, 8.0), 5.0, 5.0)
            for dx, dy in ((0, -6.2), (0, 6.2), (-6.2, 0), (6.2, 0), (-4.4, -4.4), (4.4, -4.4), (-4.4, 4.4), (4.4, 4.4)):
                p.drawLine(QPointF(8.0 + dx * 0.82, 8.0 + dy * 0.82), QPointF(8.0 + dx, 8.0 + dy))
        elif name == "link":
            p.drawRoundedRect(QRectF(2.2, 5.8, 5.6, 4.4), 2.2, 2.2)
            p.drawRoundedRect(QRectF(8.2, 5.8, 5.6, 4.4), 2.2, 2.2)
            p.drawLine(QPointF(6.2, 8.0), QPointF(9.8, 8.0))
        elif name == "refresh":
            p.drawArc(QRectF(3.0, 3.0, 10.0, 10.0), 35 * 16, 290 * 16)
            p.drawLine(QPointF(11.8, 3.0), QPointF(12.6, 6.0))
            p.drawLine(QPointF(9.5, 5.6), QPointF(12.6, 6.0))
        elif name == "headphones":
            p.drawArc(QRectF(3.0, 2.8, 10.0, 9.6), 0, 180 * 16)
            p.drawRoundedRect(QRectF(2.6, 8.0, 2.4, 4.8), 1.0, 1.0)
            p.drawRoundedRect(QRectF(11.0, 8.0, 2.4, 4.8), 1.0, 1.0)
        elif name == "lineout":
            p.drawEllipse(QPointF(8.0, 8.0), 5.0, 5.0)
            p.setBrush(col)
            p.drawEllipse(QPointF(8.0, 8.0), 1.8, 1.8)
        elif name == "optical":
            p.drawRoundedRect(QRectF(3.2, 3.2, 9.6, 9.6), 2.0, 2.0)
            p.setBrush(col)
            p.drawEllipse(QPointF(8.0, 8.0), 2.0, 2.0)
        elif name == "vu":
            p.drawLine(QPointF(3.0, 12.0), QPointF(3.0, 7.5))
            p.drawLine(QPointF(6.3, 12.0), QPointF(6.3, 4.0))
            p.drawLine(QPointF(9.7, 12.0), QPointF(9.7, 6.0))
            p.drawLine(QPointF(13.0, 12.0), QPointF(13.0, 8.5))

        p.end()
        icon.addPixmap(pm)
    return icon


class ConfirmDialog(FramelessCardWindow):
    """G-Helper 风格暗黑模态确认对话框（无刺眼白标题栏）。"""

    def __init__(
        self,
        title: str,
        message: str,
        *,
        warning: str = "",
        confirm_text: str = "确认",
        cancel_text: str = "取消",
        danger: bool = False,
        accent_key: str = DEFAULT_ACCENT,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(accent_key=accent_key, corner_radius=12, draggable=True, stay_on_top=True, parent=parent)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setFixedWidth(340)
        self.accepted = False

        self.root_layout.setContentsMargins(16, 14, 16, 14)
        self.root_layout.setSpacing(10)

        title_lbl = QLabel(title, self)
        title_lbl.setProperty("role", "title")
        self.root_layout.addWidget(title_lbl)

        body_lbl = QLabel(message, self)
        body_lbl.setWordWrap(True)
        body_lbl.setProperty("role", "secondary")
        self.root_layout.addWidget(body_lbl)

        if warning:
            warn_box = QLabel(warning, self)
            warn_box.setWordWrap(True)
            warn_box.setStyleSheet(
                f"background-color: {COLORS['danger_soft']};"
                f"border: 1px solid {COLORS['danger_border']};"
                "border-radius: 7px;"
                "padding: 7px 9px;"
                f"color: {COLORS['danger_text']};"
                "font-size: 11.5px;"
            )
            self.root_layout.addWidget(warn_box)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        cancel_btn = QPushButton(cancel_text, self)
        cancel_btn.setProperty("role", "ghost")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self._on_cancel)
        btn_row.addWidget(cancel_btn)

        confirm_btn = QPushButton(confirm_text, self)
        confirm_btn.setProperty("role", "danger" if danger else "accent")
        confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm_btn.clicked.connect(self._on_confirm)
        btn_row.addWidget(confirm_btn)

        self.root_layout.addLayout(btn_row)
        self.adjustSize()

    def _on_confirm(self) -> None:
        self.accepted = True
        self.close()

    def _on_cancel(self) -> None:
        self.accepted = False
        self.close()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._on_cancel()
            return
        super().keyPressEvent(event)

    @classmethod
    def ask(
        cls,
        title: str,
        message: str,
        *,
        warning: str = "",
        confirm_text: str = "确认",
        cancel_text: str = "取消",
        danger: bool = False,
        accent_key: str = DEFAULT_ACCENT,
        parent: Optional[QWidget] = None,
    ) -> bool:
        from PySide6.QtCore import QEventLoop

        dlg = cls(
            title,
            message,
            warning=warning,
            confirm_text=confirm_text,
            cancel_text=cancel_text,
            danger=danger,
            accent_key=accent_key,
            parent=parent,
        )
        if parent is not None and parent.isVisible():
            center = parent.frameGeometry().center()
            dlg.move(center.x() - dlg.width() // 2, center.y() - dlg.height() // 2)
        loop = QEventLoop(dlg)
        dlg.destroyed.connect(loop.quit)
        orig_close = dlg.closeEvent

        def _on_close(ev) -> None:
            orig_close(ev)
            loop.quit()

        dlg.closeEvent = _on_close  # type: ignore[method-assign]
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        loop.exec()
        result = dlg.accepted
        dlg.deleteLater()
        return result

