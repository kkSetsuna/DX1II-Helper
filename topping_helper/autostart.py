"""跨平台开机自启动管理。

- macOS: 在 ~/Library/LaunchAgents/com.topping.helper.plist 写入当前用户 LaunchAgent（无需管理员权限）。
- Windows: 兼容保留 HKCU Run 注册表项写入。
"""

from __future__ import annotations

import plistlib
import sys
from pathlib import Path
from typing import List, Optional

from . import BUNDLE_ID

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "ToppingHelper"
LAUNCH_AGENT_LABEL = BUNDLE_ID


def get_launch_agent_path() -> Path:
    """返回 macOS 当前用户 LaunchAgent plist 路径。"""
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"


def get_autostart_arguments() -> List[str]:
    """构建开机自启动参数列表（默认静默驻留菜单栏/托盘）。"""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return [str(exe), "--minimized"]

    py_exe = Path(sys.executable).resolve()
    if sys.platform == "win32":
        pythonw = py_exe.with_name("pythonw.exe")
        if pythonw.exists():
            py_exe = pythonw
    project_root = Path(__file__).resolve().parent.parent
    entry = project_root / "main.py"
    return [str(py_exe), str(entry), "--minimized"]


def get_autostart_command() -> str:
    """构建字符串形式的启动命令（供 Windows 注册表及诊断展示）。"""
    return " ".join(f'"{arg}"' for arg in get_autostart_arguments())


def is_autostart_enabled() -> bool:
    """检查当前平台是否已启用开机自启。"""
    if sys.platform == "darwin":
        plist_path = get_launch_agent_path()
        if not plist_path.exists():
            return False
        try:
            data = plistlib.loads(plist_path.read_bytes())
            return bool(data.get("RunAtLoad", False)) and bool(data.get("ProgramArguments"))
        except Exception:
            return False

    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
                return bool(str(val).strip())
        except OSError:
            return False

    return False


def set_autostart(enabled: bool, command: Optional[str] = None) -> bool:
    """开启或关闭开机自启动，返回是否操作成功。"""
    if sys.platform == "darwin":
        plist_path = get_launch_agent_path()
        try:
            if enabled:
                plist_path.parent.mkdir(parents=True, exist_ok=True)
                args = get_autostart_arguments() if command is None else [command]
                payload = {
                    "Label": LAUNCH_AGENT_LABEL,
                    "ProgramArguments": args,
                    "RunAtLoad": True,
                    "KeepAlive": False,
                    "ProcessType": "Interactive",
                }
                plist_path.write_bytes(plistlib.dumps(payload, fmt=plistlib.FMT_XML))
            else:
                if plist_path.exists():
                    plist_path.unlink()
            return True
        except OSError:
            return False

    if sys.platform == "win32":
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

    return False
