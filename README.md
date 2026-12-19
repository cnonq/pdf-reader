# PDF 阅读器（CuckooPDF）

基于 PySide6 + PyMuPDF 的 Windows 桌面 PDF 阅读器，带批注、OCR、导出与 Word 转 PDF。

当前版本：**1.3.0**

## 功能

- **阅读**：标签页、缩略图导航、页码跳转、缩放、单页/连续/双页、搜索、全屏、打印
- **清晰度开关**：流畅 / 标准 / 清晰 / 超清四档，按屏幕像素比渲染并启用平滑插值
- **批注**：手写笔、橡皮擦、文本注释、高亮、撤销/重做，可保存回 PDF
- **OCR**：框选区域识别、整页识别，结果可复制或作为文本注释写回（RapidOCR）
- **导出 PDF**：导出当前页、指定页码范围，或导出为图片；缩略图面板可勾选多页后导出
- **转 PDF**：多张图片按顺序合并为 PDF；Word / RTF / ODT / WPS 批量转 PDF
- **首页**：最近打开（按打开时间分组，可切换为最近修改）、本地目录浏览（桌面 / 下载 / 此电脑）

## 运行环境

- Windows 10 / 11
- Python 3.12（OCR 依赖 `onnxruntime`、`numpy`、`rapidocr` 目前只有 cp312 的 Windows 预编译包）

## 从源码运行

```powershell
python -m venv venv
venv\Scripts\pip install -r pdfviewer\requirements.txt
venv\Scripts\pip install rapidocr onnxruntime numpy pillow pywin32
venv\Scripts\python pdfviewer\main.py
```

或者直接双击 `启动源码版.bat`（使用 `venv\Scripts\pythonw.exe` 启动，不经过安装版）。

OCR 与 Word 转 PDF 的依赖是可选的：没装 OCR 依赖时其余功能照常可用；Word 转 PDF 需要本机装有 LibreOffice 或 Microsoft Word。

## 打包

```powershell
cd pdfviewer
..\venv\Scripts\python -m PyInstaller pdfviewer.spec --noconfirm --clean
```

再用 Inno Setup 编译 `pdfviewer\installer.iss` 生成一键安装程序。

## 参考的开源方案与组件

本项目直接使用以下开源项目，特此致谢：

- **MuPDF / PyMuPDF** — PDF 解析、渲染、批注与保存（AGPL-3.0 / 商业许可）
- **Qt for Python（PySide6）** — 界面框架（LGPL-3.0）
- **RapidOCR + ONNX Runtime** — 离线 OCR 文字识别（RapidOCR Apache-2.0，ONNX Runtime MIT；识别模型 PP-OCR）
- **LibreOffice** — Word / RTF / ODT / WPS 转 PDF 的转换引擎（MPL-2.0）

## 说明

- 设置、最近文件列表与打开时间记录保存在注册表 `HKCU\Software\CuckooPDF\Reader`
- 转换引擎查找顺序：注册表 App Paths → 常见安装目录 → PATH
