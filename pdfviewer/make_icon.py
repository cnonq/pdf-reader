import os
from PIL import Image
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import (QGuiApplication, QImage, QPainter, QColor,
                           QLinearGradient, QPainterPath, QBrush, QFont)


def render(size):
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    s = size / 256.0
    p.scale(s, s)

    # 红色圆角底
    bg = QLinearGradient(0, 0, 256, 256)
    bg.setColorAt(0.0, QColor("#EF4136"))
    bg.setColorAt(1.0, QColor("#C51F16"))
    path = QPainterPath()
    path.addRoundedRect(QRectF(6, 6, 244, 244), 54, 54)
    p.fillPath(path, QBrush(bg))

    # 白色纸页（更饱满，边距更小）
    left, top, right, bottom = 52, 30, 204, 226
    fold = 48
    page = QPainterPath()
    page.moveTo(left, top)
    page.lineTo(right - fold, top)
    page.lineTo(right, top + fold)
    page.lineTo(right, bottom)
    page.lineTo(left, bottom)
    page.closeSubpath()
    p.fillPath(page, QColor("#FFFFFF"))

    # 折角
    corner = QPainterPath()
    corner.moveTo(right - fold, top)
    corner.lineTo(right, top + fold)
    corner.lineTo(right - fold, top + fold)
    corner.closeSubpath()
    p.fillPath(corner, QColor("#D3D7DE"))

    # PDF 字样：按尺寸自适应，小图缩小字号保证不拥挤
    if size >= 24:
        px = 54 if size >= 64 else (46 if size >= 32 else 40)
        f = QFont("Arial")
        f.setPixelSize(px)
        f.setBold(True)
        f.setLetterSpacing(QFont.PercentageSpacing, 96)
        p.setFont(f)
        p.setPen(QColor("#C51F16"))
        # 文本区域限制在纸页中下部，留出边距
        p.drawText(QRectF(left + 6, 132, right - left - 12, 76),
                   Qt.AlignCenter, "PDF")

    p.end()
    return img


def main():
    app = QGuiApplication([])
    out_dir = os.path.dirname(os.path.abspath(__file__))
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = []
    for sz in sizes:
        qi = render(sz)
        buf = qi.constBits()
        imgs.append(Image.frombytes(
            "RGBA", (qi.width(), qi.height()), bytes(buf), "raw", "BGRA"))

    ico_path = os.path.join(out_dir, "app.ico")
    imgs[-1].save(ico_path, format="ICO", sizes=[(s, s) for s in sizes])
    imgs[-1].save(os.path.join(out_dir, "app.png"))
    print("生成:", ico_path, os.path.getsize(ico_path), "字节")


if __name__ == "__main__":
    main()
