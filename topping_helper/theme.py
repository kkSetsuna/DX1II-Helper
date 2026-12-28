"""G-Helper 风格白底粉重点色亮色主题配色、强调色管理、跨平台配置持久化与原生窗口样式。

同时适配 macOS (PingFang SC / SF Pro / SF Mono + ~/Library/Application Support/Topping-Helper)
与 Windows 10/11 (Segoe UI Variable / Microsoft YaHei UI / Cascadia Mono + %APPDATA%\\Topping-Helper + DWM 圆角)。
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict

from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import QWidget


COLORS: Dict[str, str] = {
    "bg_window": "#FAF8FB",
    "bg_card": "#FFFFFF",
    "bg_card_alt": "#F5EFF7",
    "bg_control": "#F4EEF5",
    "bg_hover": "#ECE1EE",
    "bg_pressed": "#E3D3E7",
    "bg_disabled": "#F6F3F7",
    "border_window": "#E5DAE8",
    "border_card": "#ECE2EE",
    "border_control": "#E1D5E4",
    "text_primary": "#1F1A24",
    "text_secondary": "#6B6072",
    "text_muted": "#92869C",
    "text_disabled": "#BBB1C4",
    "success": "#16A34A",
    "success_soft": "#ECFDF5",
    "success_border": "#86EFAC",
    "success_text": "#15803D",
    "warning": "#D97706",
    "warning_soft": "#FFFBEB",
    "warning_border": "#FCD34D",
    "warning_text": "#B45309",
    "danger": "#E11D48",
    "danger_hover": "#BE123C",
    "danger_soft": "#FFF1F2",
    "danger_border": "#FDA4AF",
    "danger_text": "#BE123C",
}


@dataclass(frozen=True)
class AccentPreset:
    """强调色预设定义（专为白底亮色 UI 调校高对比度）。"""

    key: str
    name: str
    primary: str
    hover: str
    pressed: str
    soft: str
    soft_hover: str
    border: str
    on_accent: str
    text_on_soft: str

    def qcolor(self) -> QColor:
        return QColor(self.primary)


ACCENTS: Dict[str, AccentPreset] = {
    "sakura_pink": AccentPreset(
        key="sakura_pink",
        name="樱花粉",
        primary="#F05292",
        hover="#E1397E",
        pressed="#CC286B",
        soft="#FCE7F3",
        soft_hover="#FBCFE8",
        border="#F472B6",
        on_accent="#FFFFFF",
        text_on_soft="#BE185D",
    ),
    "peach_pink": AccentPreset(
        key="peach_pink",
        name="蜜桃粉",
        primary="#FB7185",
        hover="#F43F5E",
        pressed="#E11D48",
        soft="#FFE4E6",
        soft_hover="#FECDD3",
        border="#FDA4AF",
        on_accent="#FFFFFF",
        text_on_soft="#BE123C",
    ),
    "rose_violet": AccentPreset(
        key="rose_violet",
        name="蔷薇紫粉",
        primary="#C026D3",
        hover="#A21CAF",
        pressed="#86198F",
        soft="#FAE8FF",
        soft_hover="#F5D0FE",
        border="#E879F9",
        on_accent="#FFFFFF",
        text_on_soft="#86198F",
    ),
    "sky_blue": AccentPreset(
        key="sky_blue",
        name="晴空蓝",
        primary="#2596EB",
        hover="#1A84D6",
        pressed="#146EB8",
        soft="#E0F2FE",
        soft_hover="#BAE6FD",
        border="#60B9F7",
        on_accent="#FFFFFF",
        text_on_soft="#0369A1",
    ),
}

DEFAULT_ACCENT = "sakura_pink"

_LEGACY_ACCENT_MAP: Dict[str, str] = {
    "rog_red": "sakura_pink",
    "topping_cyan": "sakura_pink",
    "aurora_blue": "sakura_pink",
    "ice_silver": "sakura_pink",
}


def get_accent(accent_key: str) -> AccentPreset:
    mapped = _LEGACY_ACCENT_MAP.get(accent_key, accent_key)
    return ACCENTS.get(mapped, ACCENTS[DEFAULT_ACCENT])


@dataclass
class AppSettings:
    """持久化用户界面偏好设置。"""

    accent: str = DEFAULT_ACCENT
    pinned: bool = False
    vu_collapsed: bool = False
    vu_muted: bool = False


def get_config_path() -> Path:
    """获取当前平台标准配置文件路径。

    - macOS: ~/Library/Application Support/Topping-Helper/config.json
    - Windows: %APPDATA%\\Topping-Helper\\config.json
    - Linux/其他: ~/.config/topping-helper/config.json
    """
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Topping-Helper" / "config.json"
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = (Path(appdata) / "Topping-Helper") if appdata else (Path.home() / ".topping-helper")
        return base / "config.json"
    return Path.home() / ".config" / "topping-helper" / "config.json"


def _get_legacy_dx1ii_config_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "DX1II-Helper" / "config.json"
    return Path.home() / ".dx1ii-helper" / "config.json"


def load_settings() -> AppSettings:
    """从本地 JSON 读取用户偏好（首次从 DX1II-Helper 升级至 Topping-Helper v2.0.0 时自动迁移旧配置）。"""
    path = get_config_path()
    src_path = path if path.exists() else _get_legacy_dx1ii_config_path()
    if not src_path.exists():
        return AppSettings()
    try:
        raw = json.loads(src_path.read_text(encoding="utf-8"))
        raw_accent = str(raw.get("accent", DEFAULT_ACCENT))
        accent = _LEGACY_ACCENT_MAP.get(raw_accent, raw_accent)
        if accent not in ACCENTS:
            accent = DEFAULT_ACCENT
        settings = AppSettings(
            accent=accent,
            pinned=bool(raw.get("pinned", False)),
            vu_collapsed=bool(raw.get("vu_collapsed", False)),
            vu_muted=bool(raw.get("vu_muted", False)),
        )
        if raw_accent != accent or src_path != path:
            save_settings(settings)
        return settings
    except Exception:
        return AppSettings()


def save_settings(settings: AppSettings) -> None:
    path = get_config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(settings), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def get_app_font(point_size: int = 9, bold: bool = False) -> QFont:
    """获取适配 macOS / Windows 中文与系统视觉的主界面字体。"""
    available = set(QFontDatabase.families())
    if sys.platform == "darwin":
        candidates = ("PingFang SC", "SF Pro Text", "Hiragino Sans GB", "Helvetica Neue")
        pt = point_size + 3  # macOS Qt 点号偏小，+3 对齐 12px 观感
    else:
        candidates = ("Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei")
        pt = point_size
    for family in candidates:
        if family in available:
            font = QFont(family, pt)
            font.setBold(bold)
            return font
    font = QFont(candidates[0], pt)
    font.setBold(bold)
    return font


def get_mono_font(point_size: int = 10, bold: bool = False) -> QFont:
    """获取用于音量、平衡与版本号读数的等宽字体。"""
    available = set(QFontDatabase.families())
    if sys.platform == "darwin":
        candidates = ("Menlo", "Monaco", "JetBrains Mono", "Courier New")
        pt = point_size + 2
    else:
        candidates = ("Cascadia Mono", "JetBrains Mono", "Consolas", "Courier New")
        pt = point_size
    for family in candidates:
        if family in available:
            font = QFont(family, pt)
            font.setBold(bold)
            return font
    font = QFont(candidates[0], pt)
    font.setBold(bold)
    return font


def apply_win11_rounded_corners(widget: QWidget, prefer_small: bool = False) -> None:
    """在 Windows 11 上启用 DWM 原生圆角并关闭暗色窗口标记；macOS 安全跳过。"""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        preference = ctypes.c_int(3 if prefer_small else 2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(33),  # DWMWA_WINDOW_CORNER_PREFERENCE
            ctypes.byref(preference),
            ctypes.sizeof(preference),
        )
        dark_val = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(20),  # DWMWA_USE_IMMERSIVE_DARK_MODE = 0 (Light)
            ctypes.byref(dark_val),
            ctypes.sizeof(dark_val),
        )
    except Exception:
        pass


def build_stylesheet(accent_key: str = DEFAULT_ACCENT) -> str:
    """构建完整的白底粉重点色 G-Helper 风格 Qt 样式表（自适应 macOS / Windows 字体）。"""
    acc = get_accent(accent_key)
    c = COLORS
    if sys.platform == "darwin":
        ui_font = '"PingFang SC", "Helvetica Neue", sans-serif'
        mono_font = '"Menlo", "Monaco", "PingFang SC", monospace'
    else:
        ui_font = '"Segoe UI Variable Text", "Microsoft YaHei UI", "Segoe UI", sans-serif'
        mono_font = '"Cascadia Mono", "Consolas", "Microsoft YaHei UI", monospace'

    return f"""
    QWidget {{
        color: {c["text_primary"]};
        font-family: {ui_font};
        font-size: 12px;
        selection-background-color: {acc.primary};
        selection-color: {acc.on_accent};
    }}

    QLabel {{
        background: transparent;
        border: none;
    }}

    QLabel[role="title"] {{
        font-size: 12.5px;
        font-weight: 700;
        letter-spacing: 0.3px;
        color: {c["text_primary"]};
    }}

    QLabel[role="section"] {{
        font-size: 11px;
        font-weight: 600;
        color: {c["text_secondary"]};
        letter-spacing: 0.3px;
    }}

    QLabel[role="muted"] {{
        font-size: 11px;
        color: {c["text_muted"]};
    }}

    QLabel[role="secondary"] {{
        font-size: 11.5px;
        color: {c["text_secondary"]};
    }}

    QLabel[role="mono"] {{
        font-family: {mono_font};
        font-weight: 600;
        color: {c["text_primary"]};
    }}

    QLabel[role="mono"]:disabled {{
        color: {c["text_disabled"]};
    }}

    QLabel[role="volume"] {{
        font-family: {mono_font};
        font-size: 17px;
        font-weight: 700;
        color: {c["text_primary"]};
    }}

    QLabel[role="volume"]:disabled {{
        color: {c["text_disabled"]};
    }}

    QLabel[role="volumeMuted"] {{
        font-family: {mono_font};
        font-size: 17px;
        font-weight: 700;
        color: {c["danger"]};
    }}

    QLabel[role="badge"] {{
        background-color: {c["bg_control"]};
        border: 1px solid {c["border_control"]};
        border-radius: 5px;
        padding: 1px 5px;
        font-size: 10px;
        font-family: {mono_font};
        color: {c["text_secondary"]};
    }}

    QLabel[role="badgeAccent"] {{
        background-color: {acc.soft};
        border: 1px solid {acc.border};
        border-radius: 5px;
        padding: 1px 5px;
        font-size: 10px;
        font-family: {mono_font};
        font-weight: 600;
        color: {acc.text_on_soft};
    }}

    QLabel[role="badgeOk"] {{
        background-color: {c["success_soft"]};
        border: 1px solid {c["success_border"]};
        border-radius: 5px;
        padding: 1px 5px;
        font-size: 10px;
        font-family: {mono_font};
        font-weight: 600;
        color: {c["success_text"]};
    }}

    QLabel[role="badgeWarn"] {{
        background-color: {c["warning_soft"]};
        border: 1px solid {c["warning_border"]};
        border-radius: 5px;
        padding: 1px 5px;
        font-size: 10px;
        font-family: {mono_font};
        font-weight: 600;
        color: {c["warning_text"]};
    }}

    QFrame[card="true"] {{
        background-color: {c["bg_card"]};
        border: 1px solid {c["border_card"]};
        border-radius: 10px;
    }}

    QFrame[subcard="true"] {{
        background-color: {c["bg_card_alt"]};
        border: 1px solid {c["border_card"]};
        border-radius: 8px;
    }}

    QFrame[divider="true"] {{
        background-color: {c["border_card"]};
        border: none;
        max-height: 1px;
        min-height: 1px;
    }}

    QPushButton {{
        background-color: {c["bg_control"]};
        border: 1px solid {c["border_control"]};
        border-radius: 7px;
        color: {c["text_primary"]};
        padding: 5px 10px;
        font-size: 12px;
        font-weight: 500;
    }}

    QPushButton:hover {{
        background-color: {c["bg_hover"]};
        border-color: #D5C4DA;
    }}

    QPushButton:pressed {{
        background-color: {c["bg_pressed"]};
    }}

    QPushButton:disabled {{
        background-color: {c["bg_disabled"]};
        border-color: #EFE8F1;
        color: {c["text_disabled"]};
    }}

    QPushButton[role="pill"] {{
        background-color: {c["bg_control"]};
        border: 1px solid {c["border_control"]};
        border-radius: 7px;
        padding: 5px 8px;
        font-size: 11.5px;
        font-weight: 500;
        color: {c["text_secondary"]};
    }}

    QPushButton[role="pill"]:hover {{
        background-color: {c["bg_hover"]};
        color: {c["text_primary"]};
        border-color: #D5C3DA;
    }}

    QPushButton[role="pill"]:checked {{
        background-color: {acc.soft};
        border: 1px solid {acc.primary};
        color: {acc.text_on_soft};
        font-weight: 600;
    }}

    QPushButton[role="pill"]:checked:hover {{
        background-color: {acc.soft_hover};
    }}

    QPushButton[role="pill"]:disabled {{
        background-color: {c["bg_disabled"]};
        border-color: #EFE8F1;
        color: {c["text_disabled"]};
    }}

    QPushButton[role="pillSolid"] {{
        background-color: {c["bg_control"]};
        border: 1px solid {c["border_control"]};
        border-radius: 7px;
        padding: 5px 8px;
        font-size: 11.5px;
        font-weight: 500;
        color: {c["text_secondary"]};
    }}

    QPushButton[role="pillSolid"]:hover {{
        background-color: {c["bg_hover"]};
        color: {c["text_primary"]};
    }}

    QPushButton[role="pillSolid"]:checked {{
        background-color: {acc.primary};
        border: 1px solid {acc.primary};
        color: {acc.on_accent};
        font-weight: 600;
    }}

    QPushButton[role="pillSolid"]:checked:hover {{
        background-color: {acc.hover};
        border-color: {acc.hover};
    }}

    QPushButton[role="pillSolid"]:disabled {{
        background-color: {c["bg_disabled"]};
        border-color: #EFE8F1;
        color: {c["text_disabled"]};
    }}

    QFrame[segmented="true"] {{
        background-color: {c["bg_card_alt"]};
        border: 1px solid {c["border_card"]};
        border-radius: 8px;
    }}

    QPushButton[role="segment"] {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 11.5px;
        font-weight: 500;
        color: {c["text_secondary"]};
    }}

    QPushButton[role="segment"]:hover {{
        background-color: rgba(31, 26, 36, 0.05);
        color: {c["text_primary"]};
    }}

    QPushButton[role="segment"]:checked {{
        background-color: {acc.primary};
        border: 1px solid {acc.primary};
        color: {acc.on_accent};
        font-weight: 600;
    }}

    QPushButton[role="segment"]:checked:hover {{
        background-color: {acc.hover};
    }}

    QPushButton[role="segment"]:disabled {{
        color: {c["text_disabled"]};
        background-color: transparent;
        border-color: transparent;
    }}

    QPushButton[role="icon"] {{
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 0px;
        color: {c["text_secondary"]};
        font-size: 13px;
    }}

    QPushButton[role="icon"]:hover {{
        background-color: {c["bg_hover"]};
        color: {c["text_primary"]};
    }}

    QPushButton[role="icon"]:pressed {{
        background-color: {c["bg_pressed"]};
    }}

    QPushButton[role="icon"]:checked {{
        background-color: {acc.soft};
        border: 1px solid {acc.border};
        color: {acc.primary};
    }}

    QPushButton[role="icon"]:disabled {{
        color: {c["text_disabled"]};
        background-color: transparent;
    }}

    QPushButton[role="mini"] {{
        background-color: {c["bg_control"]};
        border: 1px solid {c["border_control"]};
        border-radius: 6px;
        padding: 2px 6px;
        font-size: 11.5px;
        font-weight: 600;
        color: {c["text_primary"]};
    }}

    QPushButton[role="mini"]:hover {{
        background-color: {c["bg_hover"]};
        border-color: #D5C3DA;
    }}

    QPushButton[role="mini"]:pressed {{
        background-color: {c["bg_pressed"]};
    }}

    QPushButton[role="mini"]:checked {{
        background-color: {acc.soft};
        border-color: {acc.primary};
        color: {acc.text_on_soft};
    }}

    QPushButton[role="mini"]:disabled {{
        background-color: {c["bg_disabled"]};
        border-color: #EFE8F1;
        color: {c["text_disabled"]};
    }}

    QPushButton[role="mute"] {{
        background-color: {c["bg_control"]};
        border: 1px solid {c["border_control"]};
        border-radius: 6px;
        padding: 2px 6px;
        font-size: 12px;
        color: {c["text_secondary"]};
    }}

    QPushButton[role="mute"]:hover {{
        background-color: {c["bg_hover"]};
        color: {c["text_primary"]};
    }}

    QPushButton[role="mute"]:checked {{
        background-color: {c["danger_soft"]};
        border: 1px solid {c["danger"]};
        color: {c["danger_text"]};
    }}

    QPushButton[role="mute"]:disabled {{
        background-color: {c["bg_disabled"]};
        border-color: #EFE8F1;
        color: {c["text_disabled"]};
    }}

    QPushButton[role="accent"] {{
        background-color: {acc.primary};
        border: 1px solid {acc.primary};
        border-radius: 8px;
        padding: 7px 14px;
        font-size: 12.5px;
        font-weight: 600;
        color: {acc.on_accent};
    }}

    QPushButton[role="accent"]:hover {{
        background-color: {acc.hover};
        border-color: {acc.hover};
    }}

    QPushButton[role="accent"]:pressed {{
        background-color: {acc.pressed};
    }}

    QPushButton[role="danger"] {{
        background-color: {c["danger_soft"]};
        border: 1px solid {c["danger"]};
        border-radius: 7px;
        padding: 6px 12px;
        font-size: 12px;
        font-weight: 600;
        color: {c["danger_text"]};
    }}

    QPushButton[role="danger"]:hover {{
        background-color: {c["danger"]};
        color: #FFFFFF;
    }}

    QPushButton[role="danger"]:pressed {{
        background-color: {c["danger_hover"]};
        color: #FFFFFF;
    }}

    QPushButton[role="ghost"] {{
        background-color: {c["bg_card"]};
        border: 1px solid {c["border_control"]};
        border-radius: 7px;
        padding: 5px 10px;
        font-size: 11.5px;
        font-weight: 500;
        color: {c["text_primary"]};
    }}

    QPushButton[role="ghost"]:hover {{
        background-color: {c["bg_hover"]};
        border-color: #D5C3DA;
    }}

    QPushButton[role="ghost"]:checked {{
        background-color: {acc.soft};
        border: 1px solid {acc.primary};
        color: {acc.text_on_soft};
        font-weight: 600;
    }}

    QCheckBox {{
        spacing: 6px;
        color: {c["text_secondary"]};
        font-size: 11.5px;
        background: transparent;
    }}

    QCheckBox:hover {{
        color: {c["text_primary"]};
    }}

    QCheckBox:disabled {{
        color: {c["text_disabled"]};
    }}

    QCheckBox::indicator {{
        width: 15px;
        height: 15px;
        border-radius: 4px;
        border: 1px solid #CFC2D4;
        background-color: #FFFFFF;
    }}

    QCheckBox::indicator:hover {{
        border-color: {acc.primary};
    }}

    QCheckBox::indicator:checked {{
        background-color: {acc.primary};
        border-color: {acc.primary};
    }}

    QCheckBox::indicator:disabled {{
        background-color: {c["bg_disabled"]};
        border-color: #E7DFEA;
    }}

    QComboBox {{
        background-color: #FFFFFF;
        border: 1px solid {c["border_control"]};
        border-radius: 7px;
        padding: 4px 26px 4px 10px;
        color: {c["text_primary"]};
        font-size: 11.5px;
        min-height: 20px;
    }}

    QComboBox:hover {{
        background-color: #FDFBFD;
        border-color: {acc.border};
    }}

    QComboBox:on {{
        border-color: {acc.primary};
    }}

    QComboBox:disabled {{
        background-color: {c["bg_disabled"]};
        border-color: #EFE8F1;
        color: {c["text_disabled"]};
    }}

    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: top right;
        width: 22px;
        border: none;
        background: transparent;
    }}

    QComboBox::down-arrow {{
        width: 0px;
        height: 0px;
        image: none;
        border-left: 4px solid transparent;
        border-right: 4px solid transparent;
        border-top: 5px solid {c["text_secondary"]};
        margin-right: 7px;
    }}

    QComboBox QAbstractItemView {{
        background-color: #FFFFFF;
        border: 1px solid {c["border_control"]};
        border-radius: 7px;
        padding: 3px;
        color: {c["text_primary"]};
        outline: none;
        selection-background-color: {acc.soft};
        selection-color: {acc.text_on_soft};
    }}

    QComboBox QAbstractItemView::item {{
        padding: 5px 8px;
        border-radius: 5px;
        min-height: 20px;
        color: {c["text_primary"]};
    }}

    QComboBox QAbstractItemView::item:hover {{
        background-color: {c["bg_control"]};
    }}

    QComboBox QAbstractItemView::item:selected {{
        background-color: {acc.soft};
        color: {acc.text_on_soft};
    }}

    QScrollArea {{
        background: transparent;
        border: none;
    }}

    QScrollArea > QWidget > QWidget {{
        background: transparent;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
        margin: 2px 0px;
    }}

    QScrollBar::handle:vertical {{
        background: #D8CADC;
        border-radius: 3px;
        min-height: 24px;
    }}

    QScrollBar::handle:vertical:hover {{
        background: {acc.border};
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}

    QScrollBar:horizontal {{
        height: 0px;
    }}

    QMenu {{
        background-color: #FFFFFF;
        border: 1px solid {c["border_window"]};
        border-radius: 9px;
        padding: 4px;
        color: {c["text_primary"]};
        font-size: 12px;
    }}

    QMenu::item {{
        padding: 6px 24px 6px 12px;
        border-radius: 6px;
        margin: 1px 0px;
        color: {c["text_primary"]};
    }}

    QMenu::item:selected {{
        background-color: {acc.soft};
        color: {acc.text_on_soft};
    }}

    QMenu::item:disabled {{
        color: {c["text_disabled"]};
        background-color: transparent;
    }}

    QMenu::separator {{
        height: 1px;
        background: {c["border_card"]};
        margin: 4px 8px;
    }}

    QToolTip {{
        background-color: #FFFFFF;
        color: {c["text_primary"]};
        border: 1px solid {c["border_window"]};
        border-radius: 6px;
        padding: 5px 8px;
        font-size: 11px;
    }}
    """
