"""Windows 开机自启动管理（写入当前用户 HKCU Run 注册表项，无需管理员权限）。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "DX1IIHelper"


def get_autostart_command() -> str:
    """构建开机自启命令行（默认静默最小化到系统托盘）。"""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return f'"{exe}" --minimized'

    py_exe = Path(sys.executable).resolve()
    pythonw = py_exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else py_exe
    project_root = Path(__file__).resolve().parent.parent
    entry = project_root / "main.py"
    return f'"{launcher}" "{entry}" --minimized'


def is_autostart_enabled() -> bool:
    """检查注册表是否存在开机自启项。"""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(str(val).strip())
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart(enabled: bool, command: Optional[str] = None) -> bool:
    """开启或关闭开机自启，返回是否操作成功。"""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            RUN_REG_PATH,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                cmd = command or get_autostart_command()
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
