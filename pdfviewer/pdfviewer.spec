# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

block_cipher = None

hidden = []
hidden += collect_submodules("pymupdf")
hidden += collect_submodules("fitz")
hidden += collect_submodules("rapidocr")
hidden += collect_submodules("onnxruntime")
# busy_spinner 在 main_window 里是函数内延迟导入：
# 显式列入，避免未来 PyInstaller 版本收紧静态分析后打包漏掉它，
# 表现为识别时转圈不显示（import 失败被 except 吞掉）。
hidden += ["busy_spinner"]
# word_to_pdf / convert_dialogs 在 home_page 里是函数内延迟导入
# （只在点「转 PDF」时才加载），同样要显式列入，
# 否则打包后首页点转 PDF 会静默失败。
hidden += ["word_to_pdf", "convert_dialogs", "export_pdf_dialog"]
# Word 转 PDF 走 COM 自动化，pywin32 的动态模块 PyInstaller 静态分析
# 扫不到，必须显式列入。
hidden += ["win32com", "win32com.client", "pythoncom", "pywintypes"]

# RapidOCR 的 ONNX 模型必须随程序分发，否则运行时找不到
datas_ocr = collect_data_files("rapidocr", includes=["**/*.onnx", "**/*.yaml", "**/*.txt", "**/*.json"])

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        ("app.ico", "."),
        ("app.png", "."),
    ] + datas_ocr,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 注意：numpy 不能排除，RapidOCR/onnxruntime 依赖它
        "tkinter", "matplotlib", "scipy", "pandas",
        "PySide6.QtQml", "PySide6.QtQuick", "PySide6.Qt3DCore",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
        "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PDF阅读器",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="app.ico",
)
# ---- 精简体积：剔除运行时用不到的大文件 ----
# OpenCV 的 ffmpeg 视频插件（29 MB）：只做图像 OCR，不需要视频解码
# Qt 的软件 OpenGL 渲染器（20 MB）：Windows 上走系统 D3D/OpenGL
# Qt QML/Quick 模块（11 MB）：本程序是纯 Widgets
_DROP_NAMES = {
    "opencv_videoio_ffmpeg500_64.dll",
    "opengl32sw.dll",
    "qt6quick.dll",
    "qt6qml.dll",
    "qt6quickwidgets.dll",
    "qt6qmlmodels.dll",
    "qt6qmlworkerscript.dll",
    "qt6quickshapes.dll",
    "qt6quicktemplates2.dll",
    "qt6quickcontrols2.dll",
}

def _keep(entry):
    path = entry[0] if isinstance(entry, (tuple, list)) else str(entry)
    base = os.path.basename(path).lower()
    if base in _DROP_NAMES:
        return False
    # Qt 插件目录里的 quick/qml 相关子目录整目录丢弃
    lowpath = path.replace("/", "\\").lower()
    for seg in ("\\imageformats\\qquick", "\\qmltooling\\",
                "\\quick\\", "\\qml\\"):
        if seg in lowpath:
            return False
    return True

a.binaries = [b for b in a.binaries if _keep(b)]
a.datas = [d for d in a.datas if _keep(d)]

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PDF阅读器",
)
