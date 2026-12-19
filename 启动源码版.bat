@echo off
REM 从源码启动 PDF 阅读器（开发/试用新功能用，不经过安装版）
cd /d "%~dp0"
"%~dp0venv\Scripts\pythonw.exe" "%~dp0pdfviewer\main.py" %*
