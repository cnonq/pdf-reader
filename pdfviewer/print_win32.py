"""直接通过 Win32 GDI 提交打印任务，可精确控制双面等 DEVMODE 设置。

Qt 的 QPrinter.setDuplex() 在部分 Windows 驱动上不生效（设置未写入
提交给驱动的 DEVMODE），因此这里用 Win32 API 自行构造 DEVMODE 并打印。
"""

import ctypes
from ctypes import wintypes

from PySide6.QtGui import QImage

# DEVMODE 字段标志
DM_ORIENTATION = 0x00000001
DM_PAPERSIZE = 0x00000002
DM_COPIES = 0x00000100
DM_DUPLEX = 0x00001000

# 双面模式
DMDUP_SIMPLEX = 1
DMDUP_VERTICAL = 2     # 长边翻转
DMDUP_HORIZONTAL = 3   # 短边翻转

# DEVMODEW 中字段的字节偏移
_OFF_dmFields = 72
_OFF_dmOrientation = 76
_OFF_dmPaperSize = 78
_OFF_dmCopies = 86
_OFF_dmDuplex = 94

# 纸张代码
PAPER_CODES = {
    "A4": 9, "A4 横向": 9, "Letter": 1, "A3": 8, "A5": 11,
    "Legal": 5, "B5": 13,
}


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _DOCINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_int),
        ("lpszDocName", wintypes.LPCWSTR),
        ("lpszOutput", wintypes.LPCWSTR),
        ("lpszDatatype", wintypes.LPCWSTR),
        ("fwType", wintypes.DWORD),
    ]


def _load_dlls():
    winspool = ctypes.WinDLL("winspool.drv")
    gdi32 = ctypes.WinDLL("gdi32")
    winspool.DocumentPropertiesW.restype = ctypes.c_long
    winspool.DocumentPropertiesW.argtypes = [
        wintypes.HWND, wintypes.HANDLE, wintypes.LPCWSTR,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
    gdi32.CreateDCW.restype = wintypes.HDC
    gdi32.CreateDCW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
        ctypes.c_void_p]
    gdi32.StartDocW.restype = ctypes.c_int
    gdi32.StartDocW.argtypes = [wintypes.HDC, ctypes.c_void_p]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.StartPage.restype = ctypes.c_int
    gdi32.StartPage.argtypes = [wintypes.HDC]
    gdi32.EndPage.restype = ctypes.c_int
    gdi32.EndPage.argtypes = [wintypes.HDC]
    gdi32.EndDoc.restype = ctypes.c_int
    gdi32.EndDoc.argtypes = [wintypes.HDC]
    gdi32.GetDeviceCaps.restype = ctypes.c_int
    gdi32.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.StretchDIBits.restype = ctypes.c_int
    gdi32.StretchDIBits.argtypes = [
        wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
    return winspool, gdi32


def _get_devmode(winspool, printer_name):
    """获取打印机默认 DEVMODE 的字节缓冲。"""
    size = winspool.DocumentPropertiesW(
        0, 0, printer_name, None, None, 0)
    if size <= 0:
        raise RuntimeError("无法获取 DEVMODE 大小（打印机名可能无效）")
    buf = ctypes.create_string_buffer(size)
    r = winspool.DocumentPropertiesW(
        0, 0, printer_name, buf, None, 2)   # DM_OUT_BUFFER
    if r < 0:
        raise RuntimeError("读取 DEVMODE 失败")
    return buf


def _apply_options(buf, duplex, paper, orientation, copies, grayscale):
    fields = ctypes.c_ulong.from_buffer(buf, _OFF_dmFields)

    # 双面
    fields.value |= DM_DUPLEX
    d = {0: DMDUP_SIMPLEX, 1: DMDUP_VERTICAL,
         2: DMDUP_HORIZONTAL}.get(duplex, DMDUP_SIMPLEX)
    ctypes.c_short.from_buffer(buf, _OFF_dmDuplex).value = d

    # 纸张
    code = PAPER_CODES.get(paper)
    if code:
        fields.value |= DM_PAPERSIZE
        ctypes.c_short.from_buffer(buf, _OFF_dmPaperSize).value = code

    # 方向：1=纵向, 2=横向
    fields.value |= DM_ORIENTATION
    ctypes.c_short.from_buffer(buf, _OFF_dmOrientation).value = (
        2 if orientation == "横向" else 1)

    # 份数
    fields.value |= DM_COPIES
    ctypes.c_short.from_buffer(buf, _OFF_dmCopies).value = max(1, copies)
    return buf


def _stretch_image(gdi32, hdc, img, page_w, page_h):
    """把 QImage 按等比缩放居中绘制到当前页。"""
    w, h = img.width(), img.height()
    if w <= 0 or h <= 0:
        return
    scale = min(page_w / w, page_h / h)
    dw, dh = int(w * scale), int(h * scale)
    x = int((page_w - dw) / 2)
    y = int((page_h - dh) / 2)

    bmi = _BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h          # 负数 = top-down
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0      # BI_RGB

    # 保证缓冲区存活到调用结束
    bits = bytes(img.constBits())
    bits_buf = ctypes.create_string_buffer(bits, len(bits))
    SRCCOPY = 0x00CC0020
    DIB_RGB_COLORS = 0
    gdi32.StretchDIBits(
        hdc, x, y, dw, dh,
        0, 0, w, h,
        ctypes.cast(bits_buf, ctypes.c_void_p),
        ctypes.byref(bmi), DIB_RGB_COLORS, SRCCOPY)


def print_pages(printer_name, page_images, duplex=0, paper="A4",
                orientation="纵向", copies=1, grayscale=False,
                doc_name="PDF 阅读器"):
    """直接提交打印任务。

    page_images 可以是 QImage 列表，也可以是**生成器**（推荐）。
    每页绘制完即释放，不再要求全部页面同时驻留内存——
    A4@300dpi 单页 RGB 约 25 MB，一次生成 100 页会占用 2.4 GB。

    duplex: 0=单面, 1=双面长边, 2=双面短边
    返回实际打印的页数。
    """
    winspool, gdi32 = _load_dlls()

    buf = _get_devmode(winspool, printer_name)
    _apply_options(buf, duplex, paper, orientation, copies, grayscale)

    hdc = gdi32.CreateDCW("WINSPOOL", printer_name, None, buf)
    if not hdc:
        raise RuntimeError("无法创建打印机 DC")

    di = _DOCINFOW()
    di.cbSize = ctypes.sizeof(_DOCINFOW)
    di.lpszDocName = doc_name
    di.lpszOutput = None
    di.lpszDatatype = None
    di.fwType = 0

    if gdi32.StartDocW(hdc, ctypes.byref(di)) <= 0:
        gdi32.DeleteDC(hdc)
        raise RuntimeError("StartDoc 失败（打印机可能离线）")

    # 每页的物理像素尺寸（按打印机分辨率）
    HORZRES, VERTRES = 8, 10
    page_w = int(gdi32.GetDeviceCaps(hdc, HORZRES))
    page_h = int(gdi32.GetDeviceCaps(hdc, VERTRES))
    if page_w <= 0 or page_h <= 0:
        page_w, page_h = 2480, 3508   # A4 @300dpi 兜底

    printed = 0
    try:
        for i, img in enumerate(page_images):
            if img is None:
                # 某页渲染失败时跳过，但该页在打印任务里占位，
                # 避免后续页错位（双面打印时尤其重要）。
                if i > 0:
                    gdi32.StartPage(hdc)
                    gdi32.EndPage(hdc)
                continue
            if grayscale:
                img = img.convertToFormat(QImage.Format_Grayscale8)
            img = img.convertToFormat(QImage.Format_RGB32)
            if gdi32.StartPage(hdc) <= 0:
                continue
            _stretch_image(gdi32, hdc, img, page_w, page_h)
            gdi32.EndPage(hdc)
            printed += 1
    finally:
        gdi32.EndDoc(hdc)
        gdi32.DeleteDC(hdc)
    return printed
