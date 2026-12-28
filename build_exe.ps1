<#
.SYNOPSIS
    将 Topping-Helper v2.0.0 打包为无控制台黑框的独立 Windows 可执行文件 (Topping-Helper.exe)。

.DESCRIPTION
    使用项目内置 .venv 中的 PyInstaller 打包 main.py，自动生成高 DPI 8 尺寸矢量 DAC 图标
    (build\topping_helper.ico) 与 Windows 文件版本元数据 (2.0.0.0)，剔除未使用的 PySide6
    大型模块以减小体积，最终产出位于 dist\Topping-Helper.exe（或使用 -OneDir 生成目录版）。

.PARAMETER OneDir
    改为目录模式 (--onedir) 打包，适合追求极致启动速度的场景；默认单文件模式 (--onefile)。

.PARAMETER KillRunning
    若目标 Topping-Helper.exe 正在运行，打包前自动结束该进程以解除文件占用。

.EXAMPLE
    .\build_exe.ps1
    .\build_exe.ps1 -KillRunning
    .\build_exe.ps1 -OneDir
#>
[CmdletBinding()]
param(
    [switch]$OneDir,
    [switch]$KillRunning
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$PyInstallerExe = Join-Path $ProjectRoot ".venv\Scripts\pyinstaller.exe"
$EntryScript = Join-Path $ProjectRoot "main.py"
$BuildDir = Join-Path $ProjectRoot "build"
$DistDir = Join-Path $ProjectRoot "dist"
$IconPath = Join-Path $BuildDir "topping_helper.ico"
$VersionFile = Join-Path $BuildDir "win_version_info.txt"
$AppName = "Topping-Helper"

if (-not (Test-Path $PythonExe)) {
    throw "未找到虚拟环境 Python：$PythonExe。请先在项目根目录使用 uv 创建 .venv 并安装依赖。"
}
if (-not (Test-Path $PyInstallerExe)) {
    throw "未找到 PyInstaller：$PyInstallerExe。请先在 .venv 中安装 pyinstaller。"
}
if (-not (Test-Path $EntryScript)) {
    throw "未找到程序入口脚本：$EntryScript。"
}

$AppVersion = (& $PythonExe -c "import topping_helper; print(topping_helper.__version__)").Trim()
if (-not $AppVersion) {
    $AppVersion = "2.0.0"
}

$running = @(Get-Process -Name $AppName -ErrorAction SilentlyContinue)
if ($running.Count -gt 0) {
    if ($KillRunning) {
        Write-Host "[0/5] 正在结束运行中的 $AppName 进程..." -ForegroundColor Yellow
        $running | Stop-Process -Force
        Start-Sleep -Milliseconds 400
    } else {
        throw "检测到正在运行的 $AppName.exe (PID: $($running.Id -join ', '))。请先从托盘退出程序，或使用 -KillRunning 参数重试。"
    }
}

New-Item -ItemType Directory -Path $BuildDir -Force | Out-Null

Write-Host "[1/5] 正在生成白底粉重点色高 DPI 8 尺寸矢量应用图标 ($IconPath)..." -ForegroundColor Cyan
$IconGenScript = @'
import math
import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, sys.argv[2])

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap

from topping_helper.theme import DEFAULT_ACCENT, get_accent

out_path = Path(sys.argv[1])
app = QGuiApplication(sys.argv[:1])
acc = get_accent(DEFAULT_ACCENT)


def render_vector_pixmap(size: int) -> QPixmap:
    """与 tray.py 100% 同步的白底粉重点色矢量 DAC 旋钮图标（支持至 256x256 原生矢量渲染）。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(float(size) / 32.0, float(size) / 32.0)

    p.setPen(QPen(QColor("#E2C6D8"), 1.5))
    p.setBrush(QColor("#FFFFFF"))
    p.drawRoundedRect(QRectF(1.4, 1.4, 29.2, 29.2), 7.6, 7.6)

    arc_rect = QRectF(5.5, 5.7, 21.0, 21.0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#F7DFEC"), 2.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(arc_rect, -45 * 16, 270 * 16)

    span = 195
    p.setPen(QPen(QColor(acc.primary), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(arc_rect, (225 - span) * 16, span * 16)

    cx, cy = 16.0, 16.2
    p.setPen(QPen(QColor(acc.border), 1.4))
    p.setBrush(QColor("#FFF7FB"))
    p.drawEllipse(QPointF(cx, cy), 6.6, 6.6)

    angle_rad = math.radians(-50)
    p.setPen(QPen(QColor(acc.primary), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(
        QPointF(cx + math.cos(angle_rad) * 1.4, cy + math.sin(angle_rad) * 1.4),
        QPointF(cx + math.cos(angle_rad) * 5.0, cy + math.sin(angle_rad) * 5.0),
    )
    p.end()
    return pm


sizes = (16, 20, 24, 32, 48, 64, 128, 256)
png_blobs = []
for sz in sizes:
    pm = render_vector_pixmap(sz)
    img = pm.toImage()
    assert img.width() == sz and img.height() == sz, f"Unexpected icon dim {img.width()}x{img.height()}"
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    ok = img.save(buf, "PNG")
    buf.close()
    if not ok:
        raise RuntimeError(f"Failed to encode {sz}x{sz} icon PNG")
    png_blobs.append((sz, bytes(buf.data())))

header = struct.pack("<HHH", 0, 1, len(png_blobs))
offset = 6 + 16 * len(png_blobs)
entries = bytearray()
body = bytearray()
for sz, blob in png_blobs:
    dim = 0 if sz >= 256 else sz
    entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
    body += blob
    offset += len(blob)

out_path.parent.mkdir(parents=True, exist_ok=True)
out_path.write_bytes(header + bytes(entries) + bytes(body))
print(f"Generated white-pink ICO: {out_path} ({len(header) + len(entries) + len(body)} bytes, {len(png_blobs)} sizes, accent={acc.key})")
'@

$IconGenFile = Join-Path $BuildDir "_gen_icon.py"
Set-Content -Path $IconGenFile -Value $IconGenScript -Encoding UTF8
try {
    & $PythonExe $IconGenFile $IconPath $ProjectRoot
    if ($LASTEXITCODE -ne 0) {
        throw "图标生成失败 (exit=$LASTEXITCODE)"
    }
} finally {
    Remove-Item -Path $IconGenFile -ErrorAction SilentlyContinue
}

Write-Host "[2/5] 正在生成 Windows 文件版本资源 ($AppName v$AppVersion)..." -ForegroundColor Cyan
$VerParts = $AppVersion.Split(".")
$Maj = [int]($VerParts[0])
$Min = if ($VerParts.Count -gt 1) { [int]($VerParts[1]) } else { 0 }
$Pat = if ($VerParts.Count -gt 2) { [int]($VerParts[2]) } else { 0 }
$VersionContent = @"
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=($Maj, $Min, $Pat, 0),
    prodvers=($Maj, $Min, $Pat, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'Topping-Helper'),
          StringStruct('FileDescription', 'Topping-Helper Multi-Device Desktop Controller'),
          StringStruct('FileVersion', '$AppVersion'),
          StringStruct('InternalName', '$AppName'),
          StringStruct('LegalCopyright', 'Copyright (c) 2026 kkSetsuna & Topping-Helper Contributors (MIT)'),
          StringStruct('OriginalFilename', '$AppName.exe'),
          StringStruct('ProductName', '$AppName'),
          StringStruct('ProductVersion', '$AppVersion')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@
Set-Content -Path $VersionFile -Value $VersionContent -Encoding UTF8

Write-Host "[3/5] 正在准备 PyInstaller 打包参数..." -ForegroundColor Cyan

$ExcludedModules = @(
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DRender",
    "PySide6.QtBluetooth",
    "PySide6.QtCharts",
    "PySide6.QtConcurrent",
    "PySide6.QtDataVisualization",
    "PySide6.QtDBus",
    "PySide6.QtDesigner",
    "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtHelp",
    "PySide6.QtHttpServer",
    "PySide6.QtLocation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNfc",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPositioning",
    "PySide6.QtPrintSupport",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuick3D",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtSensors",
    "PySide6.QtSerialBus",
    "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio",
    "PySide6.QtSql",
    "PySide6.QtStateMachine",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtTextToSpeech",
    "PySide6.QtUiTools",
    "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebSockets",
    "PySide6.QtXml",
    "tkinter",
    "unittest",
    "pydoc",
    "doctest"
)

$PyArgs = @(
    "--noconfirm",
    "--clean",
    "--windowed",
    "--name", $AppName,
    "--icon", $IconPath,
    "--version-file", $VersionFile,
    "--distpath", $DistDir,
    "--workpath", (Join-Path $BuildDir "pyinstaller_win"),
    "--specpath", $BuildDir,
    "--hidden-import", "topping_helper.hid_transport",
    "--hidden-import", "topping_helper.protocol",
    "--hidden-import", "topping_helper.device_state",
    "--hidden-import", "topping_helper.controller",
    "--hidden-import", "topping_helper.constants",
    "--hidden-import", "topping_helper.simulator",
    "--hidden-import", "topping_helper.autostart",
    "--hidden-import", "topping_helper.theme",
    "--hidden-import", "topping_helper.widgets",
    "--hidden-import", "topping_helper.main_window",
    "--hidden-import", "topping_helper.extra_window",
    "--hidden-import", "topping_helper.tray",
    "--hidden-import", "topping_helper.app"
)

if ($OneDir) {
    $PyArgs += "--onedir"
} else {
    $PyArgs += "--onefile"
}

foreach ($mod in $ExcludedModules) {
    $PyArgs += @("--exclude-module", $mod)
}

$PyArgs += $EntryScript

$ModeText = if ($OneDir) { "目录模式" } else { "单文件无黑框模式" }
Write-Host "[4/5] 正在执行 PyInstaller 构建 ($AppName v$AppVersion, $ModeText)..." -ForegroundColor Cyan
& $PyInstallerExe @PyArgs
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller 打包失败 (exit=$LASTEXITCODE)"
}

Write-Host "[5/5] 正在校验构建产物..." -ForegroundColor Cyan
if ($OneDir) {
    $OutputExe = Join-Path $DistDir "$AppName\$AppName.exe"
} else {
    $OutputExe = Join-Path $DistDir "$AppName.exe"
}

if (-not (Test-Path $OutputExe)) {
    throw "未找到预期打包输出文件：$OutputExe"
}

$Item = Get-Item $OutputExe
$SizeMB = [math]::Round($Item.Length / 1MB, 2)
$Hash = (Get-FileHash -Path $OutputExe -Algorithm SHA256).Hash

Write-Host ""
Write-Host "Windows 打包完成！" -ForegroundColor Green
Write-Host "  可执行文件 : $($Item.FullName)"
Write-Host "  版本号     : $AppVersion"
Write-Host "  文件大小   : $SizeMB MB"
Write-Host "  SHA-256    : $Hash"
