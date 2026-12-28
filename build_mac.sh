#!/usr/bin/env bash
# Topping-Helper v2.0.0 macOS 打包脚本
# 用法:
#   ./build_mac.sh            # 构建 dist/Topping-Helper.app (LSUIElement 菜单栏常驻)
#   ./build_mac.sh --dmg      # 同时生成 dist/Topping-Helper-2.0.0-macOS-<arch>.dmg

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_ROOT"

BUILD_DMG=0
for arg in "$@"; do
  case "$arg" in
    --dmg) BUILD_DMG=1 ;;
    -h|--help)
      echo "用法: ./build_mac.sh [--dmg]"
      exit 0
      ;;
    *)
      echo "未知参数: $arg" >&2
      exit 1
      ;;
  esac
done

PYTHON_EXE="$PROJECT_ROOT/.venv/bin/python"
PYINSTALLER_EXE="$PROJECT_ROOT/.venv/bin/pyinstaller"
ENTRY_SCRIPT="$PROJECT_ROOT/main.py"
BUILD_DIR="$PROJECT_ROOT/build"
DIST_DIR="$PROJECT_ROOT/dist"
APP_NAME="Topping-Helper"
BUNDLE_ID="com.topping.helper"

if [[ ! -x "$PYTHON_EXE" ]]; then
  echo "错误：未找到虚拟环境 Python ($PYTHON_EXE)。请先使用 uv 创建 .venv 并安装依赖。" >&2
  exit 1
fi
if [[ ! -x "$PYINSTALLER_EXE" ]]; then
  echo "错误：未找到 PyInstaller ($PYINSTALLER_EXE)。请先在 .venv 中安装 pyinstaller。" >&2
  exit 1
fi

APP_VERSION="$("$PYTHON_EXE" -c 'import topping_helper; print(topping_helper.__version__)')"
ARCH="$(uname -m)"

mkdir -p "$BUILD_DIR" "$DIST_DIR"

echo "[1/5] 正在生成高 DPI 白底粉重点色矢量图标 (.icns)..."
ICONSET_DIR="$BUILD_DIR/ToppingHelper.iconset"
ICNS_PATH="$BUILD_DIR/ToppingHelper.icns"
rm -rf "$ICONSET_DIR" "$ICNS_PATH"
mkdir -p "$ICONSET_DIR"

"$PYTHON_EXE" - "$ICONSET_DIR" "$PROJECT_ROOT" <<'PYEOF'
import math
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
iconset_dir = Path(sys.argv[1])
sys.path.insert(0, sys.argv[2])

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QPixmap
from topping_helper.theme import DEFAULT_ACCENT, get_accent

app = QGuiApplication(sys.argv[:1])
acc = get_accent(DEFAULT_ACCENT)


def render_app_icon(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(float(size) / 32.0, float(size) / 32.0)

    # macOS 图标保留标准外边距，呈现圆润白底粉描边 DAC 旋钮
    p.setPen(QPen(QColor("#E2C6D8"), 1.35))
    p.setBrush(QColor("#FFFFFF"))
    p.drawRoundedRect(QRectF(2.2, 2.2, 27.6, 27.6), 7.2, 7.2)

    arc_rect = QRectF(6.0, 6.2, 20.0, 20.0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#F7DFEC"), 2.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(arc_rect, -45 * 16, 270 * 16)

    span = 195
    p.setPen(QPen(QColor(acc.primary), 2.65, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(arc_rect, (225 - span) * 16, span * 16)

    cx, cy = 16.0, 16.2
    p.setPen(QPen(QColor(acc.border), 1.3))
    p.setBrush(QColor("#FFF7FB"))
    p.drawEllipse(QPointF(cx, cy), 6.2, 6.2)

    angle_rad = math.radians(-50)
    p.setPen(QPen(QColor(acc.primary), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(
        QPointF(cx + math.cos(angle_rad) * 1.3, cy + math.sin(angle_rad) * 1.3),
        QPointF(cx + math.cos(angle_rad) * 4.8, cy + math.sin(angle_rad) * 4.8),
    )
    p.end()
    return pm


targets = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]

for filename, sz in targets:
    pm = render_app_icon(sz)
    out_file = iconset_dir / filename
    if not pm.save(str(out_file), "PNG"):
        raise RuntimeError(f"导出图标 PNG 失败: {out_file}")

print(f"已生成 10 尺寸 macOS iconset ({iconset_dir})")
PYEOF

iconutil -c icns "$ICONSET_DIR" -o "$ICNS_PATH"
echo "已合成图标: $ICNS_PATH"

echo "[2/5] 正在执行 PyInstaller 打包 ($APP_NAME v$APP_VERSION, macOS $ARCH)..."
rm -rf "$DIST_DIR/$APP_NAME.app" "$DIST_DIR/$APP_NAME"

EXCLUDED_MODULES=(
  PySide6.Qt3DAnimation PySide6.Qt3DCore PySide6.Qt3DExtras PySide6.Qt3DInput
  PySide6.Qt3DLogic PySide6.Qt3DRender PySide6.QtBluetooth PySide6.QtCharts
  PySide6.QtConcurrent PySide6.QtDataVisualization PySide6.QtDBus PySide6.QtDesigner
  PySide6.QtGraphs PySide6.QtGraphsWidgets PySide6.QtHelp PySide6.QtHttpServer
  PySide6.QtLocation PySide6.QtMultimedia PySide6.QtMultimediaWidgets PySide6.QtNfc
  PySide6.QtOpenGL PySide6.QtOpenGLWidgets PySide6.QtPdf PySide6.QtPdfWidgets
  PySide6.QtPositioning PySide6.QtPrintSupport PySide6.QtQml PySide6.QtQuick
  PySide6.QtQuick3D PySide6.QtQuickControls2 PySide6.QtQuickWidgets
  PySide6.QtRemoteObjects PySide6.QtScxml PySide6.QtSensors PySide6.QtSerialBus
  PySide6.QtSerialPort PySide6.QtSpatialAudio PySide6.QtSql PySide6.QtStateMachine
  PySide6.QtSvg PySide6.QtSvgWidgets PySide6.QtTest PySide6.QtTextToSpeech
  PySide6.QtUiTools PySide6.QtWebChannel PySide6.QtWebEngineCore
  PySide6.QtWebEngineQuick PySide6.QtWebEngineWidgets PySide6.QtWebSockets
  PySide6.QtXml tkinter unittest pydoc doctest
)

PY_ARGS=(
  --noconfirm
  --clean
  --windowed
  --onedir
  --name "$APP_NAME"
  --icon "$ICNS_PATH"
  --osx-bundle-identifier "$BUNDLE_ID"
  --distpath "$DIST_DIR"
  --workpath "$BUILD_DIR/pyinstaller_mac"
  --specpath "$BUILD_DIR"
  --hidden-import topping_helper.hid_transport
  --hidden-import topping_helper.protocol
  --hidden-import topping_helper.device_state
  --hidden-import topping_helper.controller
  --hidden-import topping_helper.constants
  --hidden-import topping_helper.simulator
  --hidden-import topping_helper.autostart
  --hidden-import topping_helper.theme
  --hidden-import topping_helper.widgets
  --hidden-import topping_helper.main_window
  --hidden-import topping_helper.extra_window
  --hidden-import topping_helper.tray
  --hidden-import topping_helper.app
)

for mod in "${EXCLUDED_MODULES[@]}"; do
  PY_ARGS+=(--exclude-module "$mod")
done

PY_ARGS+=("$ENTRY_SCRIPT")

"$PYINSTALLER_EXE" "${PY_ARGS[@]}"

APP_BUNDLE="$DIST_DIR/$APP_NAME.app"
if [[ ! -d "$APP_BUNDLE" ]]; then
  echo "错误：未生成预期的应用包 $APP_BUNDLE" >&2
  exit 1
fi

# 清理 PyInstaller --onedir --windowed 产生的冗余非 bundle 目录
rm -rf "$DIST_DIR/$APP_NAME"

echo "[3/5] 正在写入 Info.plist 元数据 (v$APP_VERSION, LSUIElement=True)..."
"$PYTHON_EXE" - "$APP_BUNDLE/Contents/Info.plist" "$APP_VERSION" "$BUNDLE_ID" "$APP_NAME" <<'PYEOF'
import plistlib
import sys
from pathlib import Path

plist_path = Path(sys.argv[1])
version = sys.argv[2]
bundle_id = sys.argv[3]
app_name = sys.argv[4]

data = plistlib.loads(plist_path.read_bytes())
data["CFBundleName"] = app_name
data["CFBundleDisplayName"] = app_name
data["CFBundleIdentifier"] = bundle_id
data["CFBundleShortVersionString"] = version
data["CFBundleVersion"] = version
data["LSUIElement"] = True
data["NSHighResolutionCapable"] = True
data["NSPrincipalClass"] = "NSApplication"
data["LSApplicationCategoryType"] = "public.app-category.utilities"
data["NSHumanReadableCopyright"] = "Copyright © 2026 kkSetsuna & Topping-Helper Contributors (MIT)"

plist_path.write_bytes(plistlib.dumps(data, fmt=plistlib.FMT_XML))
print(f"已更新 Info.plist: version={version}, LSUIElement=True")
PYEOF

echo "[4/5] 正在对应用包执行本地 Ad-hoc 代码签名..."
if command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign - "$APP_BUNDLE" || true
fi

if [[ "$BUILD_DMG" -eq 1 ]]; then
  echo "[5/5] 正在生成 macOS 安装镜像 (.dmg)..."
  DMG_NAME="$APP_NAME-$APP_VERSION-macOS-$ARCH.dmg"
  DMG_PATH="$DIST_DIR/$DMG_NAME"
  STAGING_DIR="$BUILD_DIR/dmg_staging"
  rm -rf "$STAGING_DIR" "$DMG_PATH"
  mkdir -p "$STAGING_DIR"
  cp -R "$APP_BUNDLE" "$STAGING_DIR/"
  ln -s /Applications "$STAGING_DIR/Applications"
  hdiutil create \
    -volname "$APP_NAME $APP_VERSION" \
    -srcfolder "$STAGING_DIR" \
    -ov -format UDZO \
    "$DMG_PATH" >/dev/null
  rm -rf "$STAGING_DIR"
  DMG_SIZE="$(du -sh "$DMG_PATH" | awk '{print $1}')"
  DMG_SHA="$(shasum -a 256 "$DMG_PATH" | awk '{print $1}')"
  echo "  DMG 镜像   : $DMG_PATH ($DMG_SIZE)"
  echo "  SHA-256    : $DMG_SHA"
else
  echo "[5/5] 跳过 DMG 打包（如需生成安装包，请追加 --dmg 参数）。"
fi

APP_SIZE="$(du -sh "$APP_BUNDLE" | awk '{print $1}')"
echo ""
echo "macOS 打包完成！"
echo "  应用包路径 : $APP_BUNDLE"
echo "  应用版本号 : $APP_VERSION"
echo "  应用包体积 : $APP_SIZE"
