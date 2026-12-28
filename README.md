# Topping-Helper v2.0.0

> 面向 **macOS & Windows** 双平台的拓品（TOPPING）桌面解码耳放轻量化托盘/菜单栏控制程序（原名 **DX1II-Helper**，v2.0.0 起更名为 **Topping-Helper**）。

- **双平台原生零依赖 HID**：macOS 直调原生 `IOKit / CoreFoundation`（非独占打开，不干扰 CoreAudio 音频播放），Windows 保留原生 `setupapi / hid / kernel32` Overlapped 异步通道，无需安装 `hidapi` / `libusb` 第三方动态库。
- **v2.0.0 多机型自适应引擎**：自动识别所有共享 `VID=0x152A, PID=0x8750` 与 16 字节 Shifted-Frame HID 协议的拓品桌面机型，界面与扩展配置根据机型能力动态调整。
- **内置真实线协议设备模拟器**：无需手头持有物理硬件即可使用 `--demo <family>` 或菜单栏「模拟预览」体验并测试各机型面板与协议链路。

---

## 支持机型矩阵

| 机型 | 协议族 | 验证状态 | 主要控制能力 |
| :--- | :--- | :--- | :--- |
| **TOPPING DX1 II** | Next v2 (`0xC0`) + Legacy | **macOS / Windows 双端真机实测** | HP/LO/OPT 路由掩码、独立/联动音量、0dB 纯解码、增益、F-1~F-8 滤波、机内 PEQ 与路由、C1~C3 场景、麦克风、3 通道实时 VU、旋钮/循环范围/遥控器 |
| **TOPPING DX5 II**（含 DX5 II 2000） | Gen2 (`0x71xx`, 45/52 帧快照) | **官方 WebHID + 开源实机工具双源交叉验证**（建议固件 ≥ v2.27 / v2.40） | 7 路输出、4 路输入、0.5/1.0 dB 步进音量、高低增益、前级/纯解码、PEQ、Crossfeed（卷积/简易）、C1/C2 场景、实时 VU、屏幕/蓝牙/12V 触发/旋钮 |
| **TOPPING E50 II** | Gen2 (`0x71xx`, 49 帧快照) | **基于官方 WebHID 协议实现**（待机主实测反馈） | RCA/TRS/双路输出、分段音量（0~-50dB 0.5dB / -51~-99dB 1dB）、4V/5V 输出电平、6 档 PCM 滤波、PEQ、C1/C2 场景、实时 VU、蓝牙/极性/息屏 |
| **TOPPING DX9 Discrete** | Gen2 (`0x71xx`, 56 帧快照) | **基于官方 WebHID 协议实现**（待机主实测反馈） | 11 路输出（Line/Pre/6.35/4.4/XLR4）、8 路输入（含 AES/IIS/双光纤/双同轴）、高低增益、10 组 PEQ、Crossfeed、C1/C2 场景、实时 VU |
| **TOPPING D900** | Gen2 (`0x71xx`, 51 帧快照) | **基于官方 WebHID 协议实现**（待机主实测反馈） | DAC/前级/全输出、8 路输入、`-99.0 ~ +8.0 dB` 音量、4V/5V 电平、10 组 PEQ、Crossfeed、C1/C2 场景、实时 VU |

> **说明**：使用独立 64 字节协议的 **D10 III / UC5 / DS3 / L50 II**、仅支持旧版 Topping Tune PEQ 的 **D50 III / D90 III**，以及无 HID 控制接口的旧款机型（如 **E30 / D10s / DX3 Pro+**）不在本协议族支持范围内。

---

## 快速开始

### 环境要求

- **macOS**：macOS 12+（Apple Silicon / Intel 均可），Python 3.11+
- **Windows**：Windows 10 / 11 (x64)，Python 3.11+

### 安装依赖与源码运行

推荐使用 [uv](https://docs.astral.sh/uv/) 创建虚拟环境：

```bash
# macOS / Linux
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python main.py
```

```powershell
# Windows (PowerShell)
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
.venv\Scripts\python.exe main.py
```

### 命令行参数

- `--minimized`：启动后静默驻留菜单栏 / 系统托盘，不自动弹出面板（开机自启默认参数）。
- `--demo {dx1ii,dx5ii,e50ii,dx9d,d900}`：以指定机型的虚拟硬件协议模拟模式启动（例如 `.venv/bin/python main.py --demo dx5ii`）。
- `--version`：打印程序版本号（`Topping-Helper 2.0.0`）。

---

## 双平台打包指南 (v2.0.0)

### macOS（生成 `.app` 与可选 `.dmg`）

```bash
chmod +x build_mac.sh
./build_mac.sh        # 产出 dist/Topping-Helper.app (菜单栏常驻 LSUIElement=True)
./build_mac.sh --dmg  # 同时产出 dist/Topping-Helper-2.0.0-macOS-<arch>.dmg
```

### Windows（生成独立 `.exe`）

```powershell
.\build_exe.ps1               # 产出 dist\Topping-Helper.exe (含 v2.0.0.0 版本信息与多尺寸图标)
.\build_exe.ps1 -KillRunning  # 若已有实例运行则自动关闭后再打包
.\build_exe.ps1 -OneDir       # 改为目录版打包
```

同时项目包含 [`.github/workflows/release.yml`](.github/workflows/release.yml)，支持通过 GitHub Actions 一键同步构建 macOS (`arm64` / `x86_64`) `.dmg` 与 Windows (`x64`) `.exe` 双端安装包。

---

## 配置与自启动位置

- **配置文件**：
  - macOS：`~/Library/Application Support/Topping-Helper/config.json`
  - Windows：`%APPDATA%\Topping-Helper\config.json`（首次启动自动兼容迁移旧版 `DX1II-Helper` 主题偏好）
- **开机自启**：
  - macOS：`~/Library/LaunchAgents/com.topping.helper.plist`（免管理员权限）
  - Windows：`HKCU\Software\Microsoft\Windows\CurrentVersion\Run\ToppingHelper`

---

## 单元测试

所有单元测试完全在内存中通过 Mock / Simulated Transport 执行，**绝不向物理设备发送写入指令**：

```bash
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
```

---

## 开源协议与致谢

本项目基于 **MIT License** 开源，DX5 II 社区协议资料参考了 [topping-dx5ii-linux](https://github.com/tcreswick/topping-dx5ii-linux) 与 [topping-dx5-ii-power-toggle](https://github.com/WiiChef/topping-dx5-ii-power-toggle)。
