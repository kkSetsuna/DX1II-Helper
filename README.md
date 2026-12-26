# DX1 II Helper

致敬华硕 **G-Helper** 极简硬件控台交互理念、采用 **瓷白底 × 樱花粉重点色** 清透视觉设计的 **Topping DX1 II** Windows 系统托盘轻量化控制软件。

直接通过 Windows 原生 HID API（`setupapi.dll` / `hid.dll` / `kernel32.dll`）与硬件通信，**零第三方驱动依赖、无需打开浏览器、低内存与极低后台占用**，开机静默驻留托盘，点击即用。

![主控制面板与 Extra 扩展面板预览](assets/preview-main-extra.png)

<details>
<summary>查看更多状态预览（待机磨砂白遮罩、离线重连与 4 状态白底粉托盘图标）</summary>

![待机态、离线态与 4 状态白底粉矢量图标](assets/preview-states-icons.png)

</details>

---

## 下载与安装

### 方式一：从 GitHub Releases 直接下载独立 EXE（推荐）

前往本项目 [Releases 页面](https://github.com/kkSetsuna/DX1II-Helper/releases) 下载最新版 `DX1II-Helper.exe`（免安装、无控制台黑框、单文件即点即用）：

```powershell
# 正常启动（打开主面板并驻留托盘）
.\DX1II-Helper.exe

# 启动后仅静默驻留系统托盘
.\DX1II-Helper.exe --minimized
```

### 方式二：从源码运行

环境要求：Windows 10 / Windows 11（64 位）、Python 3.13+、PySide6。

```powershell
# 安装依赖（推荐使用 uv）
uv venv .venv --python 3.13
uv pip install -e ".[dev]"

# 正常启动
.\.venv\Scripts\python.exe main.py

# 使用 pythonw 无控制台黑框启动
.\.venv\Scripts\pythonw.exe main.py

# 静默启动到系统托盘
.\.venv\Scripts\pythonw.exe main.py --minimized
```

---

## 核心功能

### 1. 紧凑白底粉重点色主悬浮控制面板（一屏直达）
- **状态顶栏**：实时在线 / 待机 / 离线指示灯、当前音频流采样率徽章（如 `PCM 192kHz` / `DSD64` / `未锁定`）、主固件版本号（如 `v3.24`）、VU 折叠开关、置顶图钉、电源待机 / 唤醒键与收起键。
- **3 通道实时 Mini VU 电平条**：自绘 L / R / MIC 平滑衰减电平条与峰值削波红点；**窗口隐藏到托盘或折叠时自动退订设备 VU 帧**，后台几乎零开销。
- **输出与主音量**：
  - 独立多选输出路由胶囊：`耳机 HP` / `线路 LO` / `光纤 OPT`（防误关最后一路），支持 `0dB 固定输出`（切换前二次安全确认）。
  - 双路输出时支持 `模拟音量 / 光纤音量` 目标切换与 `音量联动`。
  - 严格对齐官方非均匀步进（`-99 ~ -10 dB` 步进 `1 dB`，`-9.5 ~ 0 dB` 步进 `0.5 dB`），内置 `70 ms` 节流写入与 `1200 ms` 回显保护，拖动滑块丝滑不回弹。
  - 耳机 `低增益 (L)` / `高增益 (H)` 一键切换。
- **输入源与机内 PEQ**：
  - `USB 输入` / `OPT 光纤` 切换与实时信号锁定绿点。
  - `OFF` / `EQ1` / `EQ2` / `EQ3` 切换，**自动读取设备内真实 PEQ 预设名称**（过长自动省略号，悬停显示全名）。
  - PEQ 应用路由：`模拟` / `光纤` / `全部`。
- **硬件麦克风**：一键静音与 `0–100%` 硬件增益滑块（光纤输入阻塞或旧固件模式下自动友好提示）。
- **场景预设 C1 / C2 / C3**：单击调用，右侧磁盘图标保存当前配置（含二次确认与 0 dB 风险警示）。
- **G-Helper 风格底栏**：一键展开 / 收起侧边「更多设置 (Extra)」、开机自启勾选、4 色亮系主题强调色实时切换（默认 **樱花粉**，可选 **蜜桃粉 / 蔷薇紫粉 / 晴空蓝**，自动持久化至 `%APPDATA%\DX1II-Helper\config.json`）。

### 2. 侧边扩展高级设置面板（Extra）
点击主面板底栏 **更多设置**，紧贴主窗左侧（空间不足自动贴右侧）无缝弹出，5 个紧凑分页无需长滚动：
- **音频**：8 种 PCM 数字滤波器（`F-1` ~ `F-8`，含中英文说明）、模拟 & 光纤双极声道平衡（`L 19 ~ 0 ~ R 19` + 居中归零）、光纤输入模式（`OPT d-1` / `OPT d-2`）。
- **显示电源**：机身屏幕亮度（低 / 中 / 高）、常驻显示（音量 `d-U` / 采样率 `d-S`）、自动息屏（`5s / 10s / 30s / 60s / 永不`）、自动待机（`1分 / 5分 / 10分 / 永不`）。
- **按键遥控**：前面板旋钮单击 / 双击全部 17 种动作映射 + **「测试触发」** 按钮；红外遥控器总开关、左右方向键与静音键模式。
- **循环范围**：6 组按键循环候选项掩码（普通输出 / 0 dB 输出 / PEQ 路由 / PCM 滤波器 / 本地 PEQ / 场景），每组强制至少保留 1 项。
- **设备系统**：型号、可一键复制的序列号、硬件版本、主固件版本、UAC2 / UAC1 固件版本、协议模式、重连与同步按钮、红色高危区「恢复出厂设置」（二次确认弹窗含「同时重置机内 PEQ 预设」复选框）。

### 3. 系统托盘与守护机制
- **白底粉重点色多分辨率矢量托盘与应用图标**：纯白圆角底板搭配细腻粉灰描边与樱花粉 DAC 音量弧，在浅色和深色任务栏均清晰锐利，并随设备在线、待机、静音与主题色动态变化；悬停 Tooltip 实时展示当前路由、音量与采样率（例如 `DX1 II · LO · -5.0 dB · PCM 192kHz`）。
- **右键高频快捷菜单**：输出路由、0 dB 固定、输入源、耳机增益、PEQ 预设、调用场景、静音、待机 / 唤醒、打开 Extra、开机自启、重连与退出。
- **单实例防多开**：重复启动时自动唤醒已有实例的主面板并立即退出新进程。
- **自动热插拔重连**：后台每 1.5 秒静默检测设备上线并自动恢复同步，无阻塞主线程风险。

---

## 硬件兼容性

- **操作系统**：Windows 10 / Windows 11（64 位）
- **硬件设备**：Topping DX1 II（`VID=0x152A, PID=0x8750`，完整支持 Next 协议 `0xC0` 固件如 `v3.24`，并保留 Legacy 固件基础控制回退）

---

## 快捷操作说明

| 操作 | 效果 |
| --- | --- |
| **左键点击系统托盘图标** | 在任务栏右下角瞬间弹出 / 收起主控制面板 |
| **右键点击系统托盘图标** | 打开高频快捷菜单（输出 / 输入 / 增益 / PEQ / 场景 / 静音 / 待机 / 退出） |
| **点击桌面其他区域** | 自动收起主面板（点亮右上角图钉「置顶」或打开 Extra 面板时保持显示） |
| **按 `Esc` 键** | 快速收起当前聚焦的 Extra 面板或未置顶的主面板 |
| **鼠标滚轮悬停在音量 / 麦克风 / 平衡滑块上** | 按硬件合法步进精细微调 |
| **右键点击 Mini VU 电平条** | 静音 / 暂停 VU 显示或折叠隐藏 VU 条（同时退订硬件 VU 帧） |
| **拖拽顶部标题区域** | 自由微调主面板或 Extra 面板位置（主窗移动时 Extra 自动贴边跟随） |

---

## 单元测试与独立 EXE 打包

### 运行单元测试（纯内存 Mock，不修改任何硬件设置）
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### 打包为独立 `DX1II-Helper.exe`
```powershell
# 默认单文件无黑框模式 -> dist\DX1II-Helper.exe
.\build_exe.ps1

# 若已有实例正在运行，自动结束后重新打包
.\build_exe.ps1 -KillRunning

# 可选：生成目录模式 (dist\DX1II-Helper\DX1II-Helper.exe) 以加快冷启动速度
.\build_exe.ps1 -OneDir
```

---

## 项目目录结构

```text
dx1ii-helper/
├── main.py                     # 程序入口
├── pyproject.toml              # 项目与依赖配置
├── build_exe.ps1               # PyInstaller 无黑框 EXE 一键打包脚本
├── LICENSE                     # MIT 开源许可证
├── README.md                   # 项目说明文档
├── assets/                     # 界面与托盘图标预览图
├── dx1ii_helper/
│   ├── hid_transport.py        # Windows 原生 ctypes Overlapped HID 传输层
│   ├── protocol.py             # 16 字节帧 / CRC16 / 音量 / PEQ / VU / Next 协议编解码
│   ├── device_state.py         # 不可变 DeviceState / MicState / VuSnapshot 模型
│   ├── controller.py           # 统一设备控制器（握手 / 心跳 / 节流 / 回显保护 / VU 管理）
│   ├── constants.py            # 官方中英文枚举词典、滤波器说明与文案
│   ├── theme.py                # 白底粉重点色亮系主题 QSS、4 色强调色与配置持久化
│   ├── widgets.py              # 自定义圆角悬浮窗、滑块、开关、MiniVuMeter 与矢量图标
│   ├── main_window.py          # 主悬浮控制面板
│   ├── extra_window.py         # 5 分页高级设置 (Extra) 扩展窗口与出厂确认框
│   ├── tray.py                 # 自绘多分辨率托盘图标与高频右键菜单
│   ├── autostart.py            # HKCU Run 注册表开机静默自启管理
│   └── app.py                  # QLocalServer 单实例防多开与全局应用协调器
└── tests/
    └── test_protocol.py        # 协议编解码、拼包器与控制器单元测试
```

---

## 开源协议

本项目采用 [MIT License](LICENSE) 开源，版权所有 © 2026 [kkSetsuna](https://github.com/kkSetsuna)。
