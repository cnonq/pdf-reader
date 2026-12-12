"""Word 转 PDF。

转换引擎按优先级尝试：
1. LibreOffice（soffice --headless --convert-to pdf）——排版还原度高、
   支持 .doc/.docx/.rtf/.odt，不依赖 Office。
2. Microsoft Word（COM 自动化）——本机装了 Office 时兜底。

LibreOffice 的路径不硬编码：依次查注册表 App Paths、常见安装目录、
PATH，兼容绿色版与自定义安装目录。
"""

import os
import shutil
import subprocess
import sys
import tempfile

WORD_EXTS = (".doc", ".docx", ".rtf", ".odt", ".wps")


def _reg_query(key, value):
    """查注册表，失败返回 None（不抛异常）。"""
    try:
        import winreg
    except ImportError:
        return None
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, key) as k:
                val, _ = winreg.QueryValueEx(k, value)
                if val and os.path.exists(val):
                    return val
        except Exception:
            continue
    return None


def find_libreoffice():
    """返回 soffice.exe 的完整路径，找不到返回 None。"""
    # 1) 注册表（覆盖自定义安装目录）
    p = _reg_query(
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\soffice.exe",
        "")
    if p:
        return p
    # 2) 常见安装位置（含绿色版放在其他盘的情况）
    candidates = []
    for drive in ("C:", "D:", "E:", "F:", "G:", "I:"):
        for base in (r"Program Files", r"Program Files (x86)", ""):
            if base:
                candidates.append(os.path.join(
                    drive + "\\", base, "LibreOffice", "program",
                    "soffice.exe"))
            else:
                candidates.append(os.path.join(
                    drive + "\\", "LibreOffice", "program", "soffice.exe"))
    candidates.append(r"I:\yingyong\LibreOffice\program\soffice.exe")
    for c in candidates:
        if os.path.exists(c):
            return c
    # 3) PATH
    which = shutil.which("soffice") or shutil.which("soffice.exe")
    return which


def has_word():
    """本机是否装有 Microsoft Word（COM 可用）。"""
    try:
        import win32com.client  # noqa: F401
    except Exception:
        return False
    return True


def available_engines():
    """返回可用引擎名列表，按优先级排序。"""
    out = []
    if find_libreoffice():
        out.append("LibreOffice")
    if has_word():
        out.append("Word")
    return out


def _convert_libreoffice(src, out_dir, soffice):
    """用 LibreOffice 转换。返回 (成功, 输出路径或错误信息)。"""
    # soffice 的 --outdir 只接受目录，文件名沿用源文件名
    want = os.path.join(
        out_dir, os.path.splitext(os.path.basename(src))[0] + ".pdf")
    try:
        if os.path.exists(want):
            os.remove(want)
    except Exception:
        pass
    cmd = [soffice, "--headless", "--norestore",
           "--convert-to", "pdf", "--outdir", out_dir, src]
    try:
        # LibreOffice 首次启动较慢，给足超时
        r = subprocess.run(cmd, capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return False, "LibreOffice 转换超时"
    except Exception as ex:
        return False, "调用 LibreOffice 失败：%s" % ex
    if not os.path.exists(want):
        detail = (r.stderr or r.stdout or b"").decode("utf-8", "ignore")[:200]
        return False, "LibreOffice 未生成 PDF。%s" % detail
    return True, want


def _convert_word(src, out_path):
    """用 Microsoft Word（COM）转换。返回 (成功, 输出路径或错误信息)。"""
    try:
        import win32com.client as win32
    except Exception as ex:
        return False, "pywin32 不可用：%s" % ex
    word = None
    doc = None
    try:
        word = win32.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        doc = word.Documents.Open(
            os.path.abspath(src), ReadOnly=True, AddToRecentFiles=False)
        # 17 = wdFormatPDF
        doc.SaveAs(os.path.abspath(out_path), FileFormat=17)
        doc.Close(SaveChanges=0)
        doc = None
    except Exception as ex:
        return False, "Word 转换失败：%s" % ex
    finally:
        try:
            if doc is not None:
                doc.Close(SaveChanges=0)
        except Exception:
            pass
        try:
            if word is not None:
                word.Quit()
        except Exception:
            pass
    if not os.path.exists(out_path):
        return False, "Word 未生成 PDF"
    return True, out_path


def convert(src, out_path, engine="auto"):
    """把 Word 文档转成 PDF。

    src: 源文件路径（.doc/.docx/.rtf/.odt/.wps）
    out_path: 目标 PDF 路径
    engine: "auto"（优先 LibreOffice，其次 Word）| "libreoffice" | "word"

    返回 (成功, 输出路径或错误信息)。
    """
    if not os.path.isfile(src):
        return False, "文件不存在：%s" % src
    ext = os.path.splitext(src)[1].lower()
    if ext not in WORD_EXTS:
        return False, "不支持的格式：%s（支持 %s）" % (
            ext, " / ".join(WORD_EXTS))
    out_dir = os.path.dirname(os.path.abspath(out_path)) or "."
    if not os.path.isdir(out_dir):
        try:
            os.makedirs(out_dir, exist_ok=True)
        except Exception as ex:
            return False, "无法创建输出目录：%s" % ex

    errors = []
    order = []
    if engine == "libreoffice":
        order = ["libreoffice"]
    elif engine == "word":
        order = ["word"]
    else:
        order = ["libreoffice", "word"]

    for name in order:
        if name == "libreoffice":
            soffice = find_libreoffice()
            if not soffice:
                errors.append("未找到 LibreOffice")
                continue
            # LibreOffice 输出到目录，文件名固定为源文件名，
            # 需要再改名为用户指定的 out_path
            ok, res = _convert_libreoffice(src, out_dir, soffice)
            if not ok:
                errors.append(res)
                continue
            if os.path.abspath(res) != os.path.abspath(out_path):
                try:
                    if os.path.exists(out_path):
                        os.remove(out_path)
                    os.replace(res, out_path)
                except Exception as ex:
                    errors.append("重命名失败：%s" % ex)
                    continue
            return True, out_path
        else:
            if not has_word():
                errors.append("未安装 Microsoft Word")
                continue
            ok, res = _convert_word(src, out_path)
            if not ok:
                errors.append(res)
                continue
            return True, out_path

    return False, "；".join(errors) or "没有可用的转换引擎"
